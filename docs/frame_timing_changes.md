# Step timing: what changed since the last commit

Status: 2026-12-10, compared with commit 4adf8f3. For each engine change: what it does in plain words, the code,
the evidence for and against it, and a test you can do in game. Then the DPS changes and the Parsely replays.
Where every number comes from: `docs/frame_timing_evidence.md`. The rules as the engine runs them:
`docs/engine_mechanics.md` (sections 2, 6.6, 17). Logged players are named by spec and a letter only.

## 1. The idea

The game's server works in 0.1 s steps, called **steps** here. Anything timed (a channel tick, the end of a
channel, a GCD, a cast bar) happens on the first step at or after the moment it is due, and the combat log stamps it with that
step. The last commit's engine used exact times: a channel with a 0.905 s tick ticked at 0.905 / 1.809 / 2.714 s.
The game ticks it at 1.0 / 1.9 / 2.8 s.

All of it sits behind one switch, run config `enable_frame_timing`, now **on by default**. With it off, the engine
gives the last commit's results exactly (10 configs x 10 seeds, all 0.00%).

Terms used below:

| Term | Meaning |
|---|---|
| Step | A 0.1 s step of the game's server. A channel counts its steps from its start, a cast bar from its start. Not a rotation step. The code and the run config call it a frame (`enable_frame_timing`, `frame_ceil`) |
| Due time / step of a tick | When a tick is due by the exact numbers (0.905 s), and the step it lands on (1.0 s) |
| Held press | A press made while the GCD is still running. The game holds it and fires it the moment the GCD ends, exactly on a step. The sim's rotations always press this way |
| Early end | A press in the last step before a channel's last tick: it fires that tick at once, one step early, and starts the next ability |

## 2. Summary

| # | Change | Kind | Evidence | Test | DPS (section 5) |
|---|---|---|---|---|---|
| 3.1 | Switch `enable_frame_timing`, on by default | setting | - | - | - |
| 3.2 | Channel ticks land on steps | [log] | strong | A | with 3.3: most of the change |
| 3.3 | The channel ends on its step | [log] | strong | A | with 3.2 |
| 3.4 | Clip rules wait for the tick's step | follows from 3.2 | - | A | none measured |
| 3.5 | A tick due at the moment of a press lands first | [log] | good, narrow | B | rare |
| 3.6 | DoT ticks and expiries run first at the same moment | [log] | thin | D | 0.00% everywhere |
| 3.7 | Early end: last tick one step early; an instant's next GCD from the tick's due time | [log] + [choice] | good; cooldowns open | B | Arsenal -1.65%, Dirty Fighting +0.59% |
| 3.8 | Rotations take the early end whenever they can | [choice] | parses | - | with 3.7 |
| 3.9 | Off-GCD abilities never take the early end | [choice] | none either way | C | none |
| 3.10 | A skipped optional step moves on at the early-end moment | [choice] | - | - | part of Darkness's early end |
| 3.11 | Cast bars end on their step | [log] | good (25 of 26 queued casts) | F | within noise |

## 3. The changes

### 3.1 The switch

**In plain words.** `enable_frame_timing` in a run config turns everything below on or off. It is on unless a
config says `false`. The web GUI's step timing box starts ticked, and diminishing-returns runs pass the setting on.

**Code.** `run_config.py :: RunConfig.enable_frame_timing` (read by `load_run_config`, default `True`);
`settings.py :: set_frame_timing, is_frame_timing_enabled`; `engine.py :: Simulation.__init__` copies it to
`sim.frame_timing`; every channel copies that to `ActiveChannel.on_frames` when it starts. Defaults also changed in
`web_gui.py`, `tools/simulator_ui.html` and `src/diminishing_returns/runner.py`.

**Check.** A run with the switch off matches the last commit to the last digit.

### 3.2 Channel ticks land on steps

**In plain words.** Tick k of a channel lands at `start + ceil(k x interval / 0.1) x 0.1`. The tick interval, the
number of ticks and the channel's length are unchanged; only where the ticks land moves.

**Code.** `events.py :: frame_ceil, channel_frame_time`. `abilities.py :: Ability._start_channel` schedules tick 1;
`events.py :: ChannelEffectTick.resolve` schedules each next one:

```python
offset = (self.ticks_done + 1) * self.interval      # exact due time, counted from the channel's start
if offset <= self.channel.duration + CHANNEL_END_MARGIN:
    self.schedule(sim, min(channel_frame_time(self.channel, offset), ends_at))   # lands on its step
```

**Evidence for** (evidence 3.1-3.6, 8.3):
- Measured from each cast's start, 90% of logged ticks sit within 0.02 s of a 0.1 s mark (1,133 of 1,253).
  Absolute log times are spread evenly, so the rounding is the server's, not the log writer's.
- The logs show gaps exact timing cannot produce: Marksmanship's 0.367 s tick shows up as 0.30 s and 0.40 s gaps,
  almost never 0.37 s; Kinetic Combat ticks at 0.9 / 1.8 / 2.6 s in 29 of 47 casts.
- Damage counts agree, not only timestamps: Burning (Priming Shot) is blocked on 100% of 0.7 s gaps, 79% of 0.8 s
  and 33% of 0.9 s. With even gaps it would never be blocked mid-channel.
- The Darkness test log: 10 of 10 held Depredating Volts casts tick at 1.0 / 1.9 / 2.8.
- Replays: 76% of ticks within 0.02 s of the log for channels that ran out, against 19% without steps (section 6).

**Evidence against / limits:**
- About 1 tick in 10 misses its predicted step. The late ones follow a press that was not held: it starts
  part-way through a step, so everything it times can land a step later. The early ones come with a channel-speed
  buff up at the cast (Polarity Shift, Sniper Volley, Supercharged Velocity: 53 of 59 such casts).
- The sim never starts a channel part-way through a step: its rotations always hold presses.

**Test:** A.

### 3.3 The channel ends on its step

**In plain words.** The channel ends at `start + ceil(length / 0.1) x 0.1`, the step of its last tick, not at its
exact length. That moves the next held press too: after Force Lightning at the Lightning Sorcerer's Alacrity (4.1), the
next ability starts at 2.8 s, not 2.714 s. A tick on the end's step runs before the channel closes. The timeline
view draws the channel up to that step.

**Code.** `abilities.py :: Ability._start_channel`:

```python
channel.on_frames = bool(getattr(sim, "frame_timing", False)) and channel.started_at is not None
if channel.on_frames:
    channel.ends_at = channel_frame_time(channel, scaled_duration)   # ChannelEndEvent is scheduled at ends_at
```

`events.py :: ChannelEndEvent.resolve` runs a tick due now before ending the channel;
`cast_timeline.py :: CastTimelineRecorder` shows the step end.

**Evidence for** (evidence 4.5):
- In channels that ran out, where the exact end and the step can be told apart (mostly Marksmanship and
  Sharpshooter, whose 5 ticks pin the interval), the last tick lands after the latest possible exact end in 28 of
  42 casts, always on its step, never before the exact end.
- No queued press ever comes before the last tick of a channel that ran out (308 channels). An exact end with a
  late last tick would let presses come first.
- Replays with each player's Alacrity matched to the log: 77% of ticks right with the step end, 55% with an exact
  end.

**Evidence against / limits:**
- 15 of 186 last ticks are off a step (log delay, Alacrity changing mid-fight).
- The Darkness and Corruption test characters cannot test this: their exact end and step are under 0.015 s apart.

**Test:** A (the last tick).

### 3.4 Clip rules wait for the tick's step

**In plain words.** A rotation step with a clip rule such as "end the channel after tick 2" waits until tick 2 has
landed on its step (1.9 s), not until its exact due time (1.809 s). Otherwise it would end the channel before
tick 2 lands and lose it.

**Code.** `rotation.py :: _clip_timing`:

```python
if getattr(channel, "on_frames", False):
    return False, min(channel_frame_time(channel, need * channel.tick_interval), channel.ends_at)
```

**Evidence.** Follows from 3.2. **Test:** A (tick 2 at 1.9 s).

### 3.5 A tick due at the moment of a press lands first

**In plain words.** When a press, a cancel or an interrupt ends a channel at the very moment a tick is due, that
tick lands first. Ticks due later are lost, as before.

**Code.** `abilities.py :: finish_channel` runs every tick that is due now before ending the channel:

```python
while tick_event.due_at is not None:
    due_now = tick_event.due_at <= sim.current_time + CHANNEL_END_MARGIN
    if not (due_now or (pulling and is_last)):   # "pulling": the early end, 3.7
        break
    tick_event.run_early(sim)
```

**Evidence for.** In the logs the last tick, the cancel line and the next press often share one millisecond, on the
tick's own step (27 casts in the parses).
**Evidence against.** None found. The rule is narrow: only a tick due within 0.0001 s of the press.
**Test:** B (casts where your press lands on the tick's own step). **DPS:** rare in the sim, whose rotations
press one step earlier (3.7).

### 3.6 Events on one step run in the order they were due

(Replaces "DoT ticks and effect expiries run first at the same moment", 2026-12-22.)

**In plain words.** Two things that happen on the same 0.1 s step still have an order: whichever was due first, by
its exact time before rounding up to the step, goes first.

**Code.** Ticks, expiries and effect timers carry `Event.exact_due`; `engine.py :: Simulation._queue_order` sorts by
it, then by `Event.same_due_rank` (ticks, other events, expiries and timers), then by scheduling order.

**Evidence for.** 149 raw logs: DoT ticks against effects ending on the same step go from 0% to 100% "tick first" as
the tick's due time moves from after the end to before it (227 cases). A Virulence dummy test (5 of 5) and the
Lethality Dart re-apply follow from the same rule, as do the two Hatred cases the old rule was built on.
**Evidence against / open.** Presses: they count as due on their step, which is a choice (`engine_mechanics.md`
section 2). Most of the logged evidence is DoT ticks; channel ticks rest on the Virulence test.

### 3.7 Early end

**In plain words.** A GCD press from one step before a channel's last tick's step ends the channel and fires that
tick at once: one step early, nothing lost. In the log, the last tick, the cancel line and the new ability share
one millisecond, one step before the tick's own step. Two parts are new since 2026-12-10:
- An instant's GCD counts from the later of the press and the moment the last tick was exactly due, and ends on
  the first step after that time plus the exact GCD (since 2026-12-10, later the same day). So the cast after it
  comes a step sooner than after a run-out when the two gaps (tick due -> its step, exact GCD -> its step) add up
  to 0.1 s or more, otherwise at the same step. A cast bar's GCD, cooldowns and charge recharge count from the step
  the channel would have ended on. The pressed ability itself still hits at the press.
- The press is checked again after the tick it fired. If that tick spent the Force the press needed, the press is
  refused and the rotation picks again (before, the cast went ahead unpaid).

Example, the Arsenal test at 10.5%: Blazing Bolts' last tick is due at 2.715 s, on step 2.8. A press at 2.7 fires
it at 2.7, together with Rapid Shots. Rapid Shots' GCD counts from 2.715: 2.715 + 1.3575 = 4.07, so the next cast
comes at 4.1, a step sooner than after a run-out (2.8 + 1.4 = 4.2). At 8.08% (due 2.776, GCD 1.388) it is 4.2
either way.

**Code.**
- `events.py :: channel_normal_end` (the step the channel would end on) and `channel_pull_time` (one step before
  it, `EARLY_END_FRAMES = 1`).
- `abilities.py :: finish_channel`, called by every press with `pull_last_tick=True`: from `channel_pull_time` on,
  fires the last tick first and records `caster.pulled_channel_end`.
- `abilities.py :: early_end_gcd_start` and `early_end_clock_start`, used by `Ability.apply_cooldown_locks`:

```python
from_time, grid = pulled_gcd_from   # max(press, exact due of the last tick), the channel's normal end step
exact = caster.calculate_gcd(self.base_gcd, ability=self, converted_cast_time=converted_cast_time, unrounded=True)
caster.next_gcd = round(grid + frame_ceil(from_time + exact - grid) + _gcd_stall_delay(caster), 4)
# cast bars, cooldowns and recharge: from early_end_clock_start, the channel's normal end
```

- `abilities.py :: Ability.cast`, right after the channel ends:

```python
if getattr(old_channel, "on_frames", False) and not self.can_cast(caster, target, sim):
    return False   # the tick it fired took what the press needed
```

**Evidence for:**
- Parses: of 185 casts whose last tick shares its millisecond with a cancel line, 151 land one step before the
  tick's step (27 on the step itself, 7 two steps early, 3 lost the tick) (evidence 4.7).
- The Darkness test log: a press about 0.2 s before the end of Depredating Volts fired its last tick early, with the cancel
  line and Shock (one cast, evidence 8.1).
- Replays, channels the players ended early: ticks right 61% without the early end, 82% with it; whole casts right
  14 -> 133 of 200 (section 6).
- The next press, in the parses: 13 of 13 strict cases fit the due-time rule, 7 a GCD counted from the channel's
  normal end (evidence 8.3). The replays cannot tell the two apart (section 6).

**Evidence against / limits:**
- **The step an early end can gain** is modelled since 2026-12-10 for instants (the Arsenal and Virulence tests, 13
  of 13 strict parse cases; one Snap Shot Lethal Shot against). The engine presses right on the step, so it always
  takes the gain when the Alacrity allows it; a real player pressing late in the step gets it less often. Cast bars
  that end a channel are not changed: in the Virulence test they run about a step longer (11 of 13), which counting
  their GCD from the normal end roughly matches.
- How early a press can come and still keep the tick is not known: the log has no key-press times. A press 0.5 s
  before the end cut the channel and lost the tick (Darkness test 1 a).
- 7 of 185 parse early ends landed two steps early. The user's test (2026-12-10) shows two steps early keeps the tick (7 of 7), three loses it (evidence 8.3); the engine pulls from one step only.
- The re-check after the tick is a [choice]: it is the order of a channel that runs out (its last tick, then the
  next decision).

**Test:** B. **DPS** (early end alone, 20 seeds): Arsenal live copy -1.65% +/- 0.38, Dirty Fighting +0.59% +/- 0.32,
Darkness -0.13% +/- 0.28, Marksmanship live copy -0.06% +/- 0.08 (section 5).

### 3.8 Rotations take the early end whenever they can

**In plain words.** Every rotation step with an on-GCD ability may end a channel at its early-end moment, with or
without a clip rule, and the rotation wakes up exactly then.

**Code.** `rotation.py :: early_end_open`, used in `FixedAbilityStep`, `PriorityBlockStep` and
`OptionalAbilityStep`:

```python
allow_clip = _is_busy(player) and (clip_allowed(clip, player, target, sim) or early_end_open(player, sim, ability))
```

`rotation.py :: early_end_wake` and `Rotation.next_clip_wake` wake the rotation at that moment.

**Why [choice].** A rotation plays like a good player. The Arsenal, Madness and Virulence parse players end most
channels this way (14-31 per parse; Arsenal 87 of 123 Blazing Bolts casts that kept all three ticks).
**Against.** Not every player does it: the Darkness and Kinetic Combat parse players never do (0 of 130 casts).
For Arsenal it costs DPS (section 5), so a player might be better off not doing it.
**Test:** none in game; this is about the sim's player, not the game. Test B shows how hard the moment is to hit.

### 3.9 Off-GCD abilities never take the early end

**In plain words.** Only on-GCD abilities get the automatic early-end permission of 3.8. An off-GCD ability ends a
channel only through a clip rule, as before.

**Code.** `rotation.py :: early_end_open`:

```python
if ability is None or not getattr(ability, "triggers_gcd", True):
    return False
```

**Why [choice].** The logs show the early end only with GCD presses; no log shows an off-GCD press ending a
channel early. **Test:** C. **DPS:** none in the saved configs.

### 3.10 A skipped optional step moves on at the early-end moment

**In plain words.** An optional step whose ability cannot be cast (on cooldown, its condition false) is skipped at
the channel's early-end moment, instead of holding the rotation until the channel ends. Otherwise the step after it
could never take the early end.

**Code.** `rotation.py :: OptionalAbilityStep.evaluate`:

```python
should_wait = is_early or (
    is_channeling_or_casting
    and not (getattr(player, "active_cast", None) is None and early_end_reached(player, sim))
)
```

**Why [choice].** From the early-end moment the player is ready for the next GCD press. Darkness's rotation needs
it to take the early end at all. **Test:** none in game (rotation logic).

### 3.11 Cast bars end on their step

**In plain words.** A cast bar ends on the first 0.1 s step at or after its exact cast time, counted from when it
started. A 1.3886 s Lethal Shot queued at 2.8 s ends at 4.2 s, not 4.189 s. The cast's hit and its post-activate move
with it; the GCD, the cast time and the next ability do not.

**Code.** `events.py :: cast_finish_time`, used by `abilities.py :: Ability.cast` and `cast_timeline.py`:

```python
if on_frames:
    return round(started_at + frame_ceil(cast_time), 9)
return started_at + cast_time
```

**Why [log].** Queued cast bars in the user's tests: Lethal Shot (8.02%, exact 1.3886 s) ran 1.4 s in 20 of 21;
Tracer Missile (12.32%, exact 1.1574 s) ran 1.2 s in 5 of 5 (evidence 8.3). **Not covered:** a cast bar that cuts a
channel short mostly starts inside the step after the press in the logs (likely latency); here it starts at the press.
**Test:** test 1 of evidence 8.3 (queue Tracer Missile behind Rapid Shots; the cast runs 1.2 s every time).
**DPS:** saved configs 0.00% (Dirty Fighting +0.003%); live copies, 10 seeds: Arsenal -0.29% +/- 0.61 (noise),
Marksmanship -0.17% +/- 0.17 (one seed of ten changed), Carnage 0.00%.

## 4. Tests you can do in game

### 4.1 The test characters (level 80)

| Character | Alacrity rating | Alacrity (sim) | Channel | Exact ticks (s) | On steps (s) | GCD: exact -> step |
|---|---|---|---|---|---|---|
| Lightning Sorcerer | 3274 | 10.55% | Force Lightning | 0.905 / 1.809 / 2.714 | 1.0 / 1.9 / 2.8 | 1.357 -> 1.4 |
| Darkness Assassin | 2154 | 7.45% | Depredating Volts | 0.931 / 1.862 / 2.792 | 1.0 / 1.9 / 2.8 | 1.396 -> 1.4 |
| Corruption Sorcerer | 2212 | 7.62% | Force Lightning | 0.929 / 1.858 / 2.788 | 1.0 / 1.9 / 2.8 | 1.394 -> 1.4 |
| Arsenal Mercenary | sheet 9.32% | 12.32% (+3% High Velocity Gas Cylinder) | Blazing Bolts | 0.890 / 1.781 / 2.671 | 0.9 / 1.8 / 2.7 | 1.336 -> 1.4 |
| Virulence Sniper | 2384 | 8.02% | Cull | 0.926 / 1.852 / 2.777 | 1.0 / 1.9 / 2.8 | 1.389 -> 1.4 |

Use the **Lightning Sorcerer**: its channel's exact end (2.714 s) and its step (2.8 s) are 0.086 s apart, well
beyond the log's scatter (about 0.015 s). If its character sheet shows an Alacrity other than 10.55%, the numbers
below need redoing.

**Setup for every test:** a training dummy, combat logging on, no adrenals, Polarity Shift or other Alacrity buffs.
Always **hold the press that starts the channel**: cast Affliction, then press Force Lightning while Affliction's
GCD is still running. A channel pressed from idle starts part-way through a step (3.2). Leave about 3 s between
casts so they are easy to tell apart.

**Reading the log.** Each cast starts with Force Lightning's `AbilityActivate` line: take its time as 0 and
subtract it from each later line. A press that ends a channel shows as an `AbilityCancel` line of the channel,
next to the new ability's `AbilityActivate`. To list the lines:

```powershell
Select-String -Path "<your combat log>" -Pattern "Force Lightning|Shock|Affliction" | ForEach-Object { $_.Line.Substring(0, 90) }
```

Or send me the log and I will score it.

### 4.2 Test A: ticks and the end on steps (3.2, 3.3, 3.4)

10 casts. Let each Force Lightning run out; press nothing until about 1 s after it ends.

| Tick | Engine (steps) | Last commit (exact) |
|---|---|---|
| 1 | 1.0 | 0.905 |
| 2 | 1.9 | 1.809 |
| 3 (the end) | 2.8 | 2.714 |

**Passes** if most casts show 1.0 / 1.9 / 2.8 within 0.02 s. Every tick is about 0.09 s apart between the two rules,
so even a few casts decide it.

### 4.3 Test B: the early end and the next GCD (3.5, 3.7)

20-30 casts. In each, press **Shock once**, as close to the end of the Force Lightning bar as you can (no
spamming). Then **spam Affliction**, so it fires the moment Shock's GCD ends. Each cast ends one of three ways:

| Outcome | In the log (times from Force Lightning's activation) |
|---|---|
| Too early: last tick lost | cancel line and Shock before 2.7 s, only 2 ticks |
| Early end | 3rd tick at 2.7 s, with the cancel line and Shock on the same millisecond |
| On the tick's step (3.5) | 3rd tick at 2.8 s, with the cancel line and Shock on the same millisecond |
| Ran out | 3rd tick at 2.8 s, Shock later |

For the early ends, read when Affliction fired:

| Affliction at | The engine says | The game rule (evidence 8.3) says |
|---|---|---|
| 4.1 s | every time: the engine presses at the start of the step | about 4 casts in 10: a single press arrives somewhere in the 2.7 s step and gains only in its first 0.043 s |
| 4.2 s | never | about 6 casts in 10 |

What it settles:
- About 4 in 10 at 4.1 s confirms the rule the engine uses since 2026-12-10; none at 4.1 s would mean the GCD counts
  from the channel's normal end after all.
- The share of "too early" against "early end" shows how hard the moment is to hit.
- Optional: repeat with the Darkness Assassin and Depredating Volts. Its last tick is due only 0.008 s before its
  step. If early ends are about as common as with Lightning, the game holds a press that comes shortly before the
  tick (not known today). If they are rare, the press has to land in that 0.008 s.

### 4.4 Test C: an off-GCD press near the end (3.9)

10 casts. During Force Lightning's last 0.3 s, press **Recklessness** (off-GCD) once and nothing else.

| 3rd tick | Means |
|---|---|
| 2.8 s, no cancel line | the channel ignores off-GCD presses: fits the engine |
| 2.7 s, with a cancel line | off-GCD presses take the early end too: 3.9 needs changing |
| missing | an off-GCD press cuts the channel |

### 4.5 Test D: the same-moment order (3.6)

No set-up needed: any Hatred log. For each Eradicate that lands on the same step as the 6th tick of the previous
Eradicate's Crushed, count that Crushed's ticks. **6** fits the engine (the tick runs first); **5** means the new
Eradicate ran first.

### 4.6 Test E: why Series of Shots hits are logged late (not a change; evidence 4.2)

**Answered 2026-12-10, no longer needed** (evidence 4.2): the Electrified Railgun proc each hit sets off is logged on
the step, the Series of Shots damage line about 0.056 s later (it waits for the appearance played before the
damage). The hit itself lands on the step. Kept for reference.

In the logs, Series of Shots hits land 0.04-0.08 s after their step, the entry hit included. It is not a
projectile in the game data. This test tells a distance-based delay from a fixed one, then checks the steps with
the delay removed.

- **Character:** any Sniper or Gunslinger (Series of Shots / Speed Shot is a class ability). In-combat Alacrity
  5-10% is best: ticks at 1.0 / 1.9 / 2.8 s on steps against 0.93 / 1.85 / 2.78 s exact (at 8%).
- **Control:** Overload Shot (or its Gunslinger mirror), a projectile in the data (`overload_shot`:
  `invoke_projectile`, `travel_speed` 7.0, range 10 m). In the sim's flight rule (distance / (speed x 10)) its
  hit comes about 0.03 s after the press at 2 m and 0.14 s at 10 m.
- **Do:** at a training dummy, combat logging on.
  1. Stand about 2 m away: 10 casts of Series of Shots, each left to run out, nothing pressed until 2 s after.
     Then 5 Overload Shots, 2 s apart.
  2. Stand 10 m away: 5 Overload Shots. Then 30 m away: 10 casts of Series of Shots as above.
- **Read:** per cast, each hit's time after its `AbilityActivate` line (entry, tick 1, tick 2, final hit).

| Result | Means |
|---|---|
| Series of Shots hits later at 30 m than at 2 m (and Overload Shot later at 10 m than at 2 m) | A travel time the parsed data does not show |
| Same lateness at both distances | A fixed delay or how this ability is logged; not travel |
| No lateness at all in your log | The parses' lateness came from those players' logs, not the ability |

Then subtract each cast's entry-hit lateness from its ticks: 1.0 / 1.9 / 2.8 fits steps, 0.93 / 1.85 / 2.78 fits
exact time (at 8% Alacrity; at yours, tick k is due at k x 1.0 / (1 + Alacrity) and lands on the next 0.1 s).

### 4.7 Test F: cast bars (3.11)

Character: the Arsenal Mercenary at 12.32% in combat. Its Tracer Missile (with Proficient Tracing) is a 1.3 s cast:
1.157 s exact, 1.2 s on steps. Read the cast's end from its `Spend` energy line; the damage line comes about 0.19 s
later (the missile's flight).

| Test | Do | Engine | Settles |
|---|---|---|---|
| F1, queued cast (done 2026-12-10: 5 of 5) | Press Rapid Shots, then Tracer Missile during its GCD; about 15 times | 1.2 s every time | 3.11 |
| F2, the tick's due time | Queue Blazing Bolts behind Rapid Shots; press Tracer Missile so it lands on the 2.6 s step and the last tick (due 2.671 s) is kept; about 15 good casts | the cast ends at 3.8 s | 3.8 s in some casts: the due time does not hold a cast bar back. 3.9 s every time: it does, as for instants |
| F3, latency | Repeat F2 (or any Tracer Missile ending Blazing Bolts) at a high ping, through a VPN or on a far server | - | Far fewer short casts: latency explains the late start of a cast bar that cuts a channel short |

## 5. DPS changes against the last commit

20 fixed seeds per config, paired. "Steps" is the last commit -> steps on without the early end; "Early end" is
what the early end adds on top. The two parts add up to the total. Measured before the last two changes of
2026-12-10, which are below the table.

| Config | Total | Steps | Early end | Main cause |
|---|---|---|---|---|
| Dirty Fighting | +1.79% +/- 0.38 | +1.20% +/- 0.31 | +0.59% +/- 0.32 | the last commit's stalls |
| Darkness | -0.60% +/- 0.33 | -0.46% +/- 0.45 | -0.13% +/- 0.28 | fewer Maul casts |
| Arsenal (live copy) | -0.64% +/- 0.52 | +1.04% +/- 0.54 | -1.65% +/- 0.38 | Burning blocked on the early tick |
| Marksmanship (live copy) | +0.16% +/- 0.15 | +0.23% +/- 0.21 | -0.06% +/- 0.08 | noise |
| Fury, Hatred, Immortal, Lethality, Pyrotech, Carnage (live copy) | 0.00% | 0.00% | 0.00% | no ticking channels |

These replace the 10-seed numbers of `CHANGELOG.md` (2026-12-10); `docs/frame_timing_case.md` section 4 has the
older 15-seed run of steps alone.

**The last two changes (2026-12-10)**, each against the engine just before it, 10 seeds:

| Change | Saved configs | Arsenal (live copy) | Marksmanship (live copy) | Carnage (live copy) |
|---|---|---|---|---|
| An instant's GCD from the tick's due time (3.7) | 0.00% | -0.34% +/- 0.45 | 0.00% | 0.00% |
| Cast bars on steps (3.11) | 0.00% (Dirty Fighting +0.003%) | -0.29% +/- 0.61 | -0.17% +/- 0.17 | 0.00% |

Both are within noise. The GCD gain needs the two gaps (tick due -> its step, exact GCD -> its step) to add up to
0.1 s, which the saved configs' Alacrity rarely gives. Cast bars only move their own hit, by less than 0.1 s.

**Dirty Fighting, +1.79%.**
- **The last commit lost time to stalls.** Its channels ended at their exact length (Wounding Shots 2.589 s),
  0.011 s before a whole 0.1 s step, while GCDs and cooldowns come out in whole steps. So the rotation reached
  Wounding Shots 0.011 s before its cooldown was over and retried 0.1 s later: 2.3 s stalled per fight. With steps,
  channels end on whole steps too and nothing stalls. That is the +1.20%.
- **Hemorrhaging Blast decides the size.** Its 10 s debuff echoes bleed damage, and the rotation fits two Wounding
  Shots into it. With steps, the second one's first tick lands exactly 10.0 s after Hemorrhaging Blast, the
  moment the debuff ends, together with the bleed hits that land with it (Vital Shot, Shrap Bomb, Major
  Hemorrhaging): about 50 hits per fight that get no echo. The last commit missed them too: its stalls pushed them past the end.
  - Had the last commit retried at the cooldown's end, they would have landed 0.011 s early, inside: +3.7%.
  - In the logs the debuff lasts 10.0 or 10.1 s (33 of 35 applications), and in the Virulence replays the sim
    already undercounts these echoes, steps on or off (1,008 against 1,104 logged). With a 10.1 s debuff (scratch test), steps-on Dirty
    Fighting gains +1.3%. This is the open item "timers of a whole number of steps end one step later" in
    `TODO.md`.
- **The early end, +0.59%**, is spread over several abilities; not broken down.

**Darkness, -0.60%.** Maul is cast only under Conspirator's Cloak, which Thrash and Execution proc at most once
per 10 s. Steps move casts by up to 0.1 s after each Depredating Volts, and fewer procs line up: Maul -8 casts per
fight, with the GCDs going to Depredating Volts, Wither and Execution. The early end gives 5 of them back. This is
the priority list reacting to small timing shifts, not a damage change; a player would adapt.

**Arsenal (live copy), -0.64%.**
- Steps alone +1.04%: no single cause. 0.5 more Electro Net casts per fight, and crit luck on Tracer Missile and
  Priming Shot. Burning is unchanged (232 hits).
- The early end -1.65%: the early Blazing Bolts tick comes 0.7 s after tick 2, inside Burning's rate limit, so
  Burning procs on it far less (-12 hits per fight). The parses show the same block (after a tick 2 that procced
  Burning, a last tick 0.7 s later never procs it: 0 of 14), and those players end Blazing Bolts early anyway. So
  this loss is the game's.

**Marksmanship (live copy), +0.16%.** Within noise. The last commit lost 0.6% to the same stall retry; steps remove
that and cost about as much elsewhere.

## 6. Parsely replays against the last commit

Each logged fight replayed in the sim at the logged press times (`tools/parsely_replay.py`), 13 exports: Arsenal 3,
Darkness 3, Engineering 1, Madness 3, Virulence 3 (the Marksmanship replay configs no longer load: their legendary
implant is not in the current data). 3 seeds.

| Measure | Last commit | Steps, no early end | Early end, GCD from the press | GCD from the normal end | Now |
|---|---|---|---|---|---|
| Ticks within 0.02 s of the log, channels the player ended early | 43 of 593 | 361 | 496 | 487 | 488 |
| Ticks within 0.02 s, channels that ran out | 137 of 739 | 556 of 735 | 558 of 736 | 557 of 736 | 556 of 733 |
| Casts with every tick right | 4 of 447 | 174 of 446 | 298 of 446 | 293 of 446 | 294 of 445 |
| Burning hits, Arsenal A / B / C (log 303 / 288 / 306) | 317 / 303 / 316 | 309 / 292 / 310 | 302 / 288 / 305 | 302 / 288 / 305 | 304 / 288 / 303 |
| Hits off the log, all abilities | 883 | 868 | 814 | 828 | 820 |
| Presses the sim made late | 701 | 937 | 456 | 858 | 804 |

"GCD from the press" is the early end's first version (2026-12-09), "GCD from the normal end" the second (morning of
2026-12-10). "Now" adds an instant's GCD from the tick's due time and cast bars on steps.

**The next press after an early end.** In the early ends where the sim's own press was on time, the player's next GCD
press came on the sim's GCD end in 53, a step sooner in 16 and a step later in 10 (now); with the GCD from the
normal end, 54 / 18 / 2. So the replays cannot tell the two rules apart. They do not know whether the player's next
press was held, and their Alacrity is not the player's (evidence 4.3). The in-game tests and the strict parse cases
can tell them apart, and fit the rule the engine uses now (evidence 8.3).

**Late presses.** A replay must follow the logged press times. When a player gains a step after an early end and
the sim does not, the sim is a step behind until the player pauses, and every press in between counts as late. The
first version (GCD from the press) gave the gain every time and so showed the fewest late presses, but it was wrong
in two early ends of three.

**Damage against the log** moves little (mean gap 8.9% at the last commit, 9.2% now). It depends mostly on the replay
configs' gear, not on timing.

## 7. Still open

All in `TODO.md`, "0.1 s server steps: open items":
- A cast bar that cuts a channel short starts inside the next step in the logs, at the press in the sim (3.11);
  tests F2 and F3.
- Cooldowns and charge recharge after an early end count from the channel's normal end: no evidence either way (3.7).
- Early ends two steps early: they work in game (7 of 7); the engine pulls from one step only (`EARLY_END_FRAMES` = 1).
- Timers of a whole number of steps end one step later: worth +1.3% for Dirty Fighting (section 5). This touches
  the frozen timing formulas.
- DoT and buff ticks on steps: done 2026-12-22 (`docs/engine_mechanics.md` 7.5).
- What an off-GCD press does to a channel (3.9): test C.
- Arsenal: ending Blazing Bolts early costs DPS through Burning (section 5); whether a rotation should let it run out
  is a rotation choice.
