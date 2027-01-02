# Start here: how the simulator works

This page follows one ability through the engine, from key press to damage. Read it before anything else in `docs/`.

## The idea

The simulator keeps a list of things that will happen, each with a time: "Blazing Bolts ticks at 1.0 s", "the GCD ends at
1.4 s". It takes the earliest one, carries it out, and that usually adds new things to the list. Nothing happens in between, so
time jumps from one event to the next. This is `engine.py`, and the things on the list are the classes in `events.py`.

## One press, step by step

A Mercenary with 10.5% Alacrity uses Blazing Bolts (a 3 s channel that ticks every 1 s) and then Rapid Shots.

| Time | What happens | Where |
|---|---|---|
| 0.0 s | The player is free, so the rotation is asked what to do. It answers "Blazing Bolts". | `rotation.py :: Rotation.evaluate` |
| | Is it allowed? GCD, cooldown, cost, range and conditions are checked. | `abilities.py :: Ability.can_cast` |
| | The cost is paid and the GCD and cooldown start. | `Ability.cast`, `Ability.apply_cooldown_locks` |
| | The channel starts and its first hit lands. Alacrity shortens it to 2.715 s, with a tick every 0.905 s. | `Ability._start_channel` |
| 1.0 s | First tick. It was due at 0.905 s, but the server only acts every 0.1 s. | `events.py :: ChannelEffectTick` |
| | The tick rolls accuracy, damage and crit, and lowers the dummy's health. | `events.py :: DamageHit`, `combat_math.py :: calculate_hit` |
| | Anything waiting for "a hit happened" gets its chance to trigger. | `triggers.py :: TriggerManager.dispatch` |
| 1.9 s | Second tick, the same way. | |
| 2.7 s | The third and last tick belongs on the 2.8 s step. A press one step earlier still gets it, so the rotation presses Rapid Shots now. | `rotation.py :: early_end_open` |
| | The last tick lands, the channel ends, and Rapid Shots is cast. | `abilities.py :: finish_channel` |
| 4.1 s | Rapid Shots' GCD is over and the rotation is asked again. | `events.py :: PlayerReady` |

The user's own Blazing Bolts tests show the same tick times. Why the engine does it this way: STEP-1, CHANNEL-1, CHANNEL-3 and
CHANNEL-4 in [`findings.md`](findings.md).

## Words you will meet

| Word | Meaning |
|---|---|
| **GCD** | Global cooldown: the short wait after most abilities before you can use the next one |
| **On-GCD / off-GCD** | Whether an ability uses the GCD |
| **Step** (in code: **frame**) | One of the server's 0.1 s moments. Things due in between happen on the next step |
| **Exact time** | When something is due before it is moved to a step |
| **Channel** | An ability that keeps hitting while you hold still, like Force Lightning |
| **Cast bar** | An ability that does nothing until its bar is full, like Ambush |
| **Tick** | One hit of a channel or of a damage-over-time effect |
| **Runs out** | A channel that ends by itself, at its normal end |
| **Clip** | Cutting a channel short on purpose and losing the ticks that were left |
| **Early end** (in code: **pull**) | Ending a channel just before its last tick and still getting that tick |
| **Press** | The moment the player uses an ability |
| **Held press** | A press the game remembers during the GCD or a cast bar and uses when that ends |
| **Unlock** | Something makes an ability usable: a buff it needs, or a cooldown reset |
| **Proc / trigger** | An effect that reacts to something else happening |
| **Branch** | One "when this happens, do that" part of an effect in the game data |
| **Entry effects** | The effects an ability applies as soon as it goes off |
| **Post-activate** | The game's "this ability was just used" moment |

## Where to go next

| Question | Read |
|---|---|
| Why do you think the game works like that? | [`findings.md`](findings.md) |
| What are the exact rules, in order? | [`engine_mechanics.md`](engine_mechanics.md) |
| Which file does what? | [`../ARCHITECTURE.md`](../ARCHITECTURE.md) |
| How do I add something? | [`developer_guide.md`](developer_guide.md) |
| What is still open? | [`../TODO.md`](../TODO.md) |
