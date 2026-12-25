# The case for the unlock delay (0.2 s, on by default)

Status: 2026-12-24. Run config `unlock_delay`, default `0.2`, `0` = off. This file says why the sim waits, what the tests
showed, and what is still open. The rule as the engine runs it: `docs/engine_mechanics.md` 6.7. Code:
`src/swtorsim/unlocks.py`. Logged players are named by spec only.

## 1. The rule

When something unlocks an on-GCD ability, it can be cast 0.2 s later, with one exception.

- **It needed a buff:** always 0.2 s after the buff is gained, also during the GCD or as a cast bar ends. While the buff is
  missing the game does not take a press for the ability.
- **Only its cooldown was reset:** a press for an ability on cooldown is held until the GCD and any cast bar end. A reset by then
  costs nothing (the exception); a later one costs 0.2 s. A channel holds no press (`docs/frame_timing_evidence.md` 8.1), so a
  reset on a channel's last tick is late.
- **Its cooldown simply ran out:** no delay.

Before this change the sim cast such an ability at the very moment of the unlock.

**Corrected the same day.** The first version gave no delay to any unlock that came by the end of the GCD or cast bar, buffs
included. The user's openers at 23:38 (one Snipe, then Followthrough 0.28 and 0.17 s after the bar) contradicted it, and
measuring Ambush from the end of its bar (section 4) showed why. The first version had compared press-to-press times, which hid it.

## 2. Why the question came up

A Marksmanship player asked why the sim cast Snipe after Penetrating Blasts although Followthrough stood higher in the
priority list. Followthrough was on cooldown: Blasts resets it on its last tick, and the sim picks the next ability one 0.1 s
step before that tick. Checking what the game does there showed that Followthrough does not follow Blasts at once either.

## 3. In-game tests (one player, 30 ms ping, 2026-12-24)

Raw logs: `combat_2026-12-24_15_47_57_058661.txt`, `combat_2026-12-24_21_52_45_574249.txt` (Marksmanship, end of the second one
Virulence), `combat_2026-12-24_22_45_50_107773.txt` (Annihilation), `combat_2026-12-24_23_10_36_431683.txt` (Marksmanship openers).

### 3.1 Followthrough unlocked by Blasts' last tick

Every full Blasts (6 hits) followed by Followthrough within 2 s, where Blasts gave the reset or the buff. The player said they
spammed the key in the first rounds; it was not noted for every round. Time from Blasts' last hit to Followthrough's
`AbilityActivate` line:

| Delay | Rounds (25) |
|---|---|
| under 0.15 s | 0 |
| 0.15-0.25 s | 17 |
| 0.25-0.35 s | 5 |
| longer (0.45, 0.57, 0.85 s: probably late presses) | 3 |

Shortest 0.180 s, median 0.22 s.

### 3.2 Followthrough usable before Blasts ended

| Pull | Set-up | Delay | Corrosive Dart tick from Followthrough |
|---|---|---|---|
| 22:32:00 | Ambush, Snipe, Corrosive Dart, Blasts | 0.004 s | none (next natural tick at 2.89 s) |
| 22:39:15 | cooldown over, Snipe (buff), Blasts | 0.004 s | none (next at 2.92 s) |

Contrast: at 22:35:40 the same Snipe gave the buff, but Followthrough's cooldown was still running: 0.200 s, tick kept. So
the buff alone is not enough; the last missing piece decides.

### 3.3 Another class, no channel: Dual Saber Throw

A bleed tick procs Pulverize, which resets Dual Saber Throw (18 s cooldown). Rounds where the proc came after the GCD and
Dual Saber Throw was still on cooldown:

| Proc | Last use before | Last press before | Delay |
|---|---|---|---|
| 22:46:52.293 | 5.9 s | 2.9 s | 0.100 s |
| 22:48:55.232 | 8.5 s | 3.0 s | 0.196 s |
| 22:49:31.123 | 12.8 s | 2.9 s | 0.195 s |
| 22:50:08.301 | 4.6 s | 2.9 s | 0.200 s |

This rules out "a channel's end costs extra time" as the only reason for the delay.

### 3.4 Unlocked during the GCD or as a cast bar ends

- **Takedown after Cull:** Cull's first hit resets Takedown as Cull is pressed. Takedown went off 0.003 s after Cull's last hit.
- **Followthrough after two Snipes:** the first Snipe gives the buff, the second only resets the cooldown as its bar ends. 12 of
  13 casts came 1.36-1.65 s after that Snipe's press, like Snipe into Snipe (typically 1.5-1.6 s). No added delay.
- **Followthrough after one Snipe, cooldown over:** the buff arrives as the bar ends. 23:38:10 0.276 s, 23:38:37 0.168 s,
  22:35 openers 0.169 and 0.694 s. Delayed.

## 4. Older raw logs (62 files, every group member, Gunslinger mirror included)

| Case | Casts | Result |
|---|---|---|
| Followthrough used, then a full Blasts, then Followthrough | 1,823 | 6% within 0.15 s, 29% at 0.15-0.25 s, 28% at 0.25-0.35 s |
| Takedown / Ambush / Snipe after a full Blasts (not unlocked by it) | 225 / 116 / 227 | 40% / 43% / 31% within 0.15 s |
| Blasts reset by the player's own Sniper Volley, free to act | 886 | 1% under 0.05 s, 8% at 0.05-0.15 s, **49% at 0.15-0.25 s**, 26% at 0.25-0.35 s |

Unlocks as a cast bar ends, timed from the end of the bar (62 files). Ambush gives the buff and resets the cooldown:

| Case | Casts | under 0.05 s | 0.05-0.15 | 0.15-0.25 | 0.25-0.35 | later |
|---|---|---|---|---|---|---|
| Ambush > Followthrough, **buff was missing** | 2,099 | **0%** | 8% | 41% | 28% | 21% |
| Ambush > Followthrough, buff already up from a Snipe, **only the cooldown reset** | 104 | **71%** | 4% | 4% | 3% | 15% |
| Ambush > Snipe (nothing to unlock), buff was missing | 156 | 63% | 2% | 1% | 2% | 29% |
| Two Snipes > Followthrough (only the cooldown reset) | 937 | 66% | 7% | 8% | 6% | 11% |

Other classes, 330 raw logs: Assassinate after Bloodletting and Hew after Destroyer, proc 1.2-3 s after the last press, sorted by
the health of the target that was hit (both are usable below 30% without the proc). Where the proc was the unlock, 2 of 32 went
off within 0.05 s; where low health or another proc already allowed it, 23 of 80.

The delays bunch at 0.1, 0.2, 0.3 and 0.4 s with few in between, as the server's 0.1 s steps predict; 0.2 s is the largest
group. These logs do not show who was spamming the key, so their longer delays are partly late presses.

### 4.1 One more player, checked after the rule was written

Marksmanship parse 1336336 (dummy fights from 18-31 m), read by ability ID because the client is not English. It played no part in
finding the rule. Ping and key spamming are not known, but no unlock was followed by a press later than 0.35 s except two.

| Case | Casts | under 0.05 s | 0.05-0.15 | 0.15-0.25 | 0.25-0.35 | later |
|---|---|---|---|---|---|---|
| Ambush > Followthrough, buff was missing | 32 | **0** | 6 | 23 | 3 | 0 |
| Ambush > Followthrough, only the cooldown reset | 76 | **67** | 4 | 4 | 0 | 1 |
| Followthrough, one Blasts, Followthrough | 82 | **0** | 24 | 43 | 15 | 0 |
| Two Blasts in a row, Followthrough | 31 | **29** | 2 | 0 | 0 | 0 |
| Blasts reset by the player's Sniper Volley, free to act | 33 | **0** | 10 | 22 | 0 | 1 |

All five rows fit the rule. Where a delay was due, 0 of 147 casts beat it and the most common value is again 0.2 s (88 casts); 0.1 s
(40 casts, 27%) is more common than in the user's tests.

### 4.2 Is it really the buff, or the cooldown left?

Where the buff was missing, Followthrough had usually also been used more recently, so more of its cooldown was left. That could have
been the cause instead. Separately written code, tracking both states, splits the two (62 files, next press Followthrough within
1.6 s of the unlock; share that went off within 0.05 s):

| Unlock | Buff missing, cooldown **over** | Buff missing, cooldown running | Buff up, cooldown running | Buff up, cooldown over |
|---|---|---|---|---|
| Snipe's bar ends | **0% of 27** | - | - | 36% of 22 |
| Ambush's bar ends | **7% of 284** | 0% of 2,310 | **54% of 230** | 24% of 130 |
| Blasts' last tick | **1% of 341** | 0% of 2,065 | 2% of 85 | 21% of 146 |

With no cooldown left the missing buff still costs the delay, so the buff is the cause. The columns with nothing left to unlock are
well under 100% because these players do not always press at once. Not explained: the 7% after Ambush (about 20 casts); other
abilities also give the buff (Series of Shots), which this check does not track. The same code gives 0 of 114 and 88% of 76 for
the player in 4.1, and the sim gives 0.2 s or 0 s as expected in all six sequences tried.

## 5. Is it only a logging delay?

No. Corrosive Dart gives an independent clock: a Followthrough hit makes it tick, but only if the last such tick is about
0.25 s old. If Followthrough really went off at once and only its log line came late, close-range casts would lose that tick.

Older logs, 0-6 m from the target:

| Logged delay after Blasts' last hit | Kept the dart tick |
|---|---|
| under 0.05 s | 4 of 40 |
| 0.05-0.15 s | 23 of 37 |
| 0.15-0.25 s | 122 of 126 |

The player's own rounds agree: of the 9 delayed rounds with the dart ticking on Blasts' last hit, 8 gave the bonus tick
(0.29-0.86 s after that hit) and 1 was dodged. Both instant casts in 3.2 lost it.

What **is** logged late is Followthrough's damage line, about 0.23 s after the hit lands. Time its hits by the dart tick.

## 6. Why a general rule and not a list of abilities

The same rule, without naming an ability, gives the right answer for Followthrough (six set-ups), Dual Saber Throw, Takedown,
Assassinate, Hew and Blasts after Sniper Volley.

Rejected:
- **Name Followthrough after Blasts:** misses all the others, and would delay Followthrough when it was already usable.
- **Delay every unlock:** right for buffs, wrong for a cooldown reset as a cast bar ends (two Snipes).
- **No delay for anything unlocked by the end of a cast bar** (the first version): wrong for buffs (one Snipe, Ambush).
- **Compare only the start time of the needed buff:** Takedown and Assassinate accept a proc **or** a target below 30%; it would
  delay them although low health already allowed them.
- **Hold the rotation for Followthrough after Blasts instead of casting Snipe:** Snipe is a legal press there. In a scratch test
  (24 paired seeds) holding changed DPS by -0.6% to -0.9% (+/- 0.4), so priority blocks keep taking the next option.

## 7. Possible causes [inferred]

The logs show server times only: no key presses, no network traffic. These explanations are ranked by what they can account for.

**Best fit: two gates.** The game checks a press in two places.
- *Timing* (GCD, cast bar, the ability's own cooldown) does not stop a press from being held while a GCD or cast bar runs. The held
  press is checked again when that ends. Casts within 0.004 s of a cast's end are only possible if the press was already on the
  server.
- *Requirements* (the needed buff) stop the press at once, so nothing is held. After the buff arrives the client has to hear of it, a
  new press has to be made, and it has to travel back.

The hold on cooldown is confirmed on another class without any buff: Lightning Storm resets Chain Lightning as Thundering Blast
ends, and Chain Lightning then went off within 0.05 s in 36 of 60 casts (330 raw logs, 9 players). In 26 of those 36 it had been
used only 3-4 s before, on a 6 s cooldown, so the cooldown was not about to run out by itself.

**Single-press test** (`combat_2026-12-25_00_16_07_350128.txt`; the player pressed Followthrough once, halfway through a Snipe, its
cooldown long over). Buff already up from an earlier Snipe: it went off by itself as the Snipe ended (00:17:28.068, 00:17:58.561). Buff
missing: the same Snipe then gave the buff, and nothing happened (00:17:42.075). So the press was held in the first case and thrown away
in the second. Buff up but the cooldown running: Followthrough used at 00:20:04.873, two Snipes, one press halfway through the second;
it went off as that Snipe ended (00:20:09.385), 4.5 s after its last use on a 9 s cooldown. So a press on cooldown is held as well (one
round; it assumes the second Snipe resets the cooldown at its end, as Lightning Storm visibly does for Chain Lightning).

**Why about 0.2 s:** the server works in 0.1 s steps, so the way out and the way back are each rounded up to a step.

**Where this is weak:** if every press on cooldown reached the server, a spammed key should beat 0.2 s when the player is free (Dual
Saber Throw, section 3.3), because the next press is already on its way. So the client probably refuses such a press itself unless a
GCD or cast bar is running. That is a guess.

**Cannot be excluded:** the server itself updates which abilities are usable one step late. That would not depend on ping, the
two-gate explanation would. The same test at a clearly higher ping separates them.

**Ruled out:** a logging delay (section 5), slow reactions (0 of 147 in 4.1, on 0.1 s steps), a pause after every cast (Ambush into
Snipe is instant), a cost of ending a channel (3.3), and the length of the cooldown left (4.2).

## 8. Effect on DPS (up to 300 s, paired seeds)

| Preset | Seeds | Change |
|---|---|---|
| Marksmanship, 30 m | 80 | -0.38% +/- 0.21 |
| Vengeance | 80 | -0.09% +/- 0.05 |
| Deception | 80 | +0.10% +/- 0.24 |
| the other 20 presets that can run | 2 | identical |

No spec has a clear loss. Marksmanship casts 1.6 fewer Followthroughs and 1.4 more Snipes a minute. In Deception it comes up when
the rotation weaves Recklessness 0.1 s before the GCD ends: Discharge misses that GCD and is cast in the next one. In Vengeance
about one Hew in 100 is lost. Most unlocks fall early in a GCD, where the delay is over before the next press. Shieldtech has no rotation file.

## 9. Open points and what would change the rule

- **0.1 s casts exist:** 1 of 4 Dual Saber Throw rounds, about 6% of the Followthrough casts in section 4, 27% for the player in
  4.1. 0.2 s is the most common delay, not a hard minimum. The sim uses one fixed value.
- **One ping:** every controlled test was at 30 ms. If a player with a much higher ping gets a longer delay, the default should
  stay but the setting should be raised for them.
- **A nearly finished cooldown:** at 22:34:28 Followthrough followed Blasts after 0.006 s although it had been used 8.2 s before
  and its cooldown should be about 8.4 s or more at a 1.5 s GCD. The game may hold a press for a cooldown that is about to end.
  One case; the sim would wait up to 0.2 s here.
- **An off-GCD press may cost time by itself:** Recklessness pressed 1.2-1.45 s after the last ability and followed by Discharge gave
  a median press-to-press time of 1.60 s when it supplied the missing Static Charge (30 casts) and 1.56 s when charges were already up
  (21 casts); no gap was under 0.05 s in either group. So Discharge does not show the buff's delay there, and the Sniper Volley rows
  in sections 4 and 4.1 may partly show the cost of pressing Volley rather than of the reset. The rule does not rest on them. The
  sim lets an ability follow an off-GCD press at once.
- **Not covered [choice]:** off-GCD abilities, resource gains, charges, and abilities unlocked by the target's health. They may
  well behave the same, but no log or test shows it. How often they come up on time (audit below): the target dropping below
  30% (Takedown, once), Rage gained from a DoT tick (Carnage, 2 moments).

**Audit (2026-12-24).** Around every cooldown action, gained effect and charge action in 69 fights (23 presets, 120 s), each on-GCD
ability was tested for being usable just before and just after. All 454 unlocks that should wait did; the 431 cooldown resets
in time that did not come with a buff did not. A second check after every event of 46 fights found no other late unlocks than the
uncovered kinds above.

**To repeat it:** put an ability on cooldown, wait until the GCD is over, let a proc reset it while spamming only its key, and
compare the proc's `ApplyEffect` line with the ability's `AbilityActivate` line. Ten rounds that mostly fall under 0.05 s would
disprove the rule; ten that mostly fall at 0.1 s would lower the default.

## 10. Tests in the repo

`tests/test_unlock_delay.py`: a gained buff waits while free, just before the GCD ends and as a cast bar ends; a reset waits while
free but not during the GCD or as a cast bar ends with the buff up; Ambush's buff and reset together wait; an off-GCD press does
not hide a late reset; a proc adds no wait when low health already allowed the ability; swapping one ability's buff for another's
unlocks nothing (pull 22:32); a refresh does not restart the wait; the wait never passes the cooldown's own end but a near end does
not shorten a buff's wait; a cooldown that runs out has none; 0 turns it off.
