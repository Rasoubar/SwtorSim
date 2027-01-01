import unittest
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

from src.swtorsim.entities import Player
from src.swtorsim.modifiers import Modifier
from src.swtorsim.resources import BuilderPool, StandardPool, EnergyPool
from src.swtorsim.triggers import TriggerManager
from src.swtorsim.abilities import handle_resource_gain_action


class MockActiveEffect:
    def __init__(self, name, modifiers):
        self.name = name
        self.modifiers = modifiers
        self.is_expired = False
        self.stacks = 1
        self.tags = ()
        self.caster_ref = None

    def get_effective_modifiers(self):
        return self.modifiers


class TestAllThreeModifiers(unittest.TestCase):
    def setUp(self):
        self.player = Player("TestHero")
        self.player.level = 80
        self.dummy = SimpleNamespace(effects={}, hp_ratio=1.0)
        self.sim = SimpleNamespace(current_time=0.0, schedule_relative=MagicMock(), schedule_absolute=MagicMock())

    def test_trigger_proc_chance_modifier(self):
        """STAT_eff_trigger_proc_chance_percent_modifier_fixed (228) scales trigger proc chance."""
        tm = TriggerManager()
        branch_executed = []
        mock_abl = SimpleNamespace(
            fqn="abl.sith_warrior.ataru_form",
            execute_branch=lambda sim, br, caster, target, context: branch_executed.append(True) or True,
        )
        mock_branch = SimpleNamespace(
            triggers=[
                {
                    "trigger": "on_damage_dealt",
                    "tags": ["tag.abl.sith_warrior.ataru_swing_proc"],
                    "floats": {"proc_chance_percent": 20.0},
                }
            ]
        )

        tm.subscribe(
            owner_id="test_sub",
            ability=mock_abl,
            branch=mock_branch,
            caster=self.player,
            target=self.dummy,
            effect_tags=["tag.abl.sith_warrior.ataru_swing_proc"],
        )

        ctx = {"tags": ["tag.abl.sith_warrior.ataru_swing_proc"]}

        # Case 1: Without buff, random roll 35.0 > 20.0 fails
        with patch("random.random", return_value=0.35):
            tm.dispatch("on_damage_dealt", self.sim, ctx)
        self.assertEqual(len(branch_executed), 0)

        # Case 2: Apply Massacre buff (+30% proc chance: stat 228, val 0.30 -> total 50.0%)
        mod = Modifier(stat="228", value=0.30)
        self.player.effects["massacre"] = MockActiveEffect("Massacre", [mod])

        # Roll 35.0 <= 50.0 now succeeds!
        with patch("random.random", return_value=0.35):
            tm.dispatch("on_damage_dealt", self.sim, ctx)
        self.assertEqual(len(branch_executed), 1)

    def test_trigger_rate_limit_modifier(self):
        """STAT_eff_trigger_rate_limit_modifier_fixed (229) reduces trigger internal cooldown."""
        tm = TriggerManager()
        executions = []
        mock_abl = SimpleNamespace(
            fqn="abl.sith_warrior.endless_rage",
            execute_branch=lambda sim, br, caster, target, context: executions.append(sim.current_time) or True,
        )
        mock_branch = SimpleNamespace(
            triggers=[
                {
                    "trigger": "on_damage_taken",
                    "intervals": {"interval_61": 6.0},
                }
            ]
        )
        tm.subscribe(
            owner_id="sub_rage",
            ability=mock_abl,
            branch=mock_branch,
            caster=self.player,
            target=self.dummy,
        )

        ctx = {"tags": []}

        # Apply Sweeping Fury (-3.0s to ICD: stat 229, val -3.0 -> effective 3.0s)
        mod = Modifier(stat="STAT_eff_trigger_rate_limit_modifier_fixed", value=-3.0, targets=["abl.sith_warrior.endless_rage"])
        self.player.effects["sweeping_fury"] = MockActiveEffect("SweepingFury", [mod])

        # First trigger at t=0.0s
        self.sim.current_time = 0.0
        tm.dispatch("on_damage_taken", self.sim, ctx)
        self.assertEqual(executions, [0.0])

        # At t=2.0s, ICD (3.0s) has not elapsed -> should be blocked
        self.sim.current_time = 2.0
        tm.dispatch("on_damage_taken", self.sim, ctx)
        self.assertEqual(executions, [0.0])

        # At t=3.5s, ICD has elapsed -> fires!
        self.sim.current_time = 3.5
        tm.dispatch("on_damage_taken", self.sim, ctx)
        self.assertEqual(executions, [0.0, 3.5])

    def test_effect_duration_and_tick_scaling(self):
        """STAT_eff_time_duration (44) and STAT_eff_time_tick (67) scale DoT duration and tick frequency."""
        # Baseline DoT: 18.0s duration, 3.0s tick_interval -> 6 ticks
        dot_effect = SimpleNamespace(
            name="Corrosive Dart",
            duration=18.0,
            tick_interval=3.0,
            eff_ignore_alacrity=True,
            is_passive=False,
            tags=["tag.abl.agent.corrosive_dart_dot"],
            stack_charge={"nr_occurances": 1},  # as the real Corrosive Dart; without a limit it would not refresh
        )
        target = Player("Target")

        # Without buff
        target.apply_effect(self.sim, None, dot_effect, caster=self.player)
        eff = target.effects["Corrosive Dart"]
        self.assertEqual(eff.total_ticks, 6)
        self.assertAlmostEqual(eff.tick_interval, 3.0)

        # Apply Lethal Injectors (+6.0s duration to Corrosive Dart: stat 44, val 6.0 -> 24.0s -> 8 ticks)
        mod_dur = Modifier(stat="STAT_eff_time_duration", value=6.0, targets=["tag.abl.agent.corrosive_dart_dot"])
        self.player.effects["lethal_injectors"] = MockActiveEffect("LethalInjectors", [mod_dur])

        target.apply_effect(self.sim, None, dot_effect, caster=self.player)
        eff_extended = target.effects["Corrosive Dart"]
        self.assertEqual(eff_extended.total_ticks, 8)
        self.assertAlmostEqual(eff_extended.tick_interval, 3.0)

        # Apply Lightning Barrage (-33% tick interval: stat 67, val -0.33)
        mod_tick = Modifier(stat="67", value=-0.33, is_percent=True, targets=["tag.abl.agent.corrosive_dart_dot"])
        self.player.effects["barrage"] = MockActiveEffect("Barrage", [mod_tick])
        target.effects.clear()  # a refresh would keep the first application's tick interval

        target.apply_effect(self.sim, None, dot_effect, caster=self.player)
        eff_fast = target.effects["Corrosive Dart"]
        # base_tick: 3.0 * (1 - 0.33) = 2.01s -> 24 / 2.01 ~ 12 ticks
        self.assertEqual(eff_fast.total_ticks, 12)
        self.assertAlmostEqual(eff_fast.tick_interval, 2.0)

    def test_action_resource_gain_modifiers(self):
        """Action resource gain scaling: AP (91), Force (93), Energy (95)."""
        # 1. Action Points / Rage: Sundering Assault generates 2.0 Rage
        self.player.resource = BuilderPool(pool_type="Rage", max_value=12.0)
        action_rage = {"action_type": "restore_action_points", "value": 2.0}
        abl_sunder = SimpleNamespace(fqn="abl.sith_warrior.sundering_assault", tags=["rage_builder"])

        # Without buff
        handle_resource_gain_action(self.sim, self.player, action_rage, delay=0.0, ability=abl_sunder)
        self.assertEqual(self.player.resource.current_value, 2.0)

        # With Blood Rites (+50% AP gain: stat 91, val 0.50)
        mod_ap = Modifier(stat="91", value=0.50, is_percent=True)
        self.player.effects["blood_rites"] = MockActiveEffect("BloodRites", [mod_ap])
        self.player.resource.current_value = 0.0

        handle_resource_gain_action(self.sim, self.player, action_rage, delay=0.0, ability=abl_sunder)
        # 2.0 * (1 + 0.50) = 3.0 Rage
        self.assertEqual(self.player.resource.current_value, 3.0)

        # 2. Force: Lightning Recovery (+20% Force gain: stat 93, val 0.20)
        self.player.resource = StandardPool(pool_type="Force", max_value=100.0, base_regen=8.0)
        self.player.resource.current_value = 50.0
        action_force = {"action_type": "regen_force", "value": 10.0}
        abl_shroud = SimpleNamespace(fqn="abl.sith_inquisitor.force_shroud", tags=["force_gain"])

        mod_force = Modifier(stat="STAT_eff_action_restore_force_modifier_percentage", value=0.20, is_percent=True)
        self.player.effects["lightning_recovery"] = MockActiveEffect("LightningRecovery", [mod_force])

        handle_resource_gain_action(self.sim, self.player, action_force, delay=0.0, ability=abl_shroud)
        # 50.0 + (10.0 * 1.20) = 62.0 Force
        self.assertAlmostEqual(self.player.resource.current_value, 62.0)

    # Force Lightning-style channel: 3.0 s long, its own passive ("during channel") effect ticks every 0.75 s.
    FL_FQN = "abl.sith_inquisitor.force_lightning"

    def _start_channel(self, *mods):
        """Casts the channel under the given modifiers in a real simulation; returns (sim, channel)."""
        from src.swtorsim.abilities import Ability, AbilityBlueprint, Effect
        from src.swtorsim.engine import Simulation
        from src.swtorsim.entities import Dummy

        if mods:
            self.player.effects["channel_mods"] = MockActiveEffect("ChannelMods", list(mods))
        ability = Ability(AbilityBlueprint(
            name="Force Lightning",
            fqn=self.FL_FQN,
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            activation={"type": "channel", "duration": 3.0},
            tags=["force", "channeled"],
            entry_effect_ids=[1],
            effects={1: Effect(number=1, entry=True, name="Force Lightning Channel", tick_interval=0.75,
                               is_passive=True, tags=["channeled_tick"])},
        ))
        sim = Simulation()
        self.assertTrue(ability.cast(self.player, Dummy("Target", hp=1_000_000), sim))
        self.assertIsNotNone(self.player.active_channel)
        return sim, self.player.active_channel

    def _percent_mod(self, stat):
        return Modifier(stat=stat, value=-1.0 / 3.0, is_percent=True, targets=[self.FL_FQN])

    def _assert_channel(self, channel, duration, interval, ticks):
        self.assertAlmostEqual(channel.duration, duration)
        self.assertAlmostEqual(channel.tick_interval, interval)
        self.assertEqual(channel.total_ticks, ticks)

    def test_channel_without_modifiers(self):
        self._assert_channel(self._start_channel()[1], 3.0, 0.75, 4)

    def test_lightning_barrage_channel_and_tick_interaction(self):
        """Channel time (63) and tick interval (67) both down a third: the same 4 ticks in 2.0 s."""
        _sim, channel = self._start_channel(self._percent_mod("STAT_abl_time_channeling"), self._percent_mod("STAT_eff_time_tick"))
        self._assert_channel(channel, 2.0, 0.50, 4)

    def test_channel_duration_only_alteration(self):
        """Channel time (63) alone: 2.0 s with 0.75 s ticks has room for 2 whole ticks."""
        self._assert_channel(self._start_channel(self._percent_mod("63"))[1], 2.0, 0.75, 2)

    def test_tick_interval_only_alteration(self):
        """Tick interval (67) alone: 6 ticks of 0.50 s in the full 3.0 s."""
        self._assert_channel(self._start_channel(self._percent_mod("67"))[1], 3.0, 0.50, 6)

    def test_channel_and_tick_together_simulation_execution(self):
        """The shortened channel ticks at 0.5, 1.0, 1.5 and 2.0 s, then ends at 2.0 s."""
        sim, channel = self._start_channel(self._percent_mod("63"), self._percent_mod("67"))
        for tick, at in enumerate((0.5, 1.0, 1.5), start=1):
            sim.run_until(at - 0.01)
            self.assertEqual(channel.current_tick, tick - 1)
            sim.run_until(at + 0.01)
            self.assertEqual(channel.current_tick, tick)
            self.assertTrue(self.player.is_channeling)
        sim.run_until(2.01)
        self.assertEqual(channel.current_tick, 4)
        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)

    def test_active_alacrity_reduction_trio_scaling(self):
        """Tests STAT_cbt_spell_casting_reduction_percentage (256), STAT_cbt_spell_channeling_reduction_percentage (257),
        and stat_cbt_instant_reduction_percentage (274) reductions on cast time, channel duration, and GCD."""
        # Baseline checks with 0% alacrity
        self.player.stats["Alacrity"] = 0.0
        self.assertAlmostEqual(self.player.calculate_cast_time(2.0), 2.0)
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0), 3.0)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5), 1.5)

        # 1. Apply Polarity Shift / Stim Boost style haste buff: 20% reduction across all three
        mod_cast = Modifier(stat="STAT_cbt_spell_casting_reduction_percentage", value=0.20)
        mod_chan = Modifier(stat="STAT_cbt_spell_channeling_reduction_percentage", value=0.20)
        mod_inst = Modifier(stat="stat_cbt_instant_reduction_percentage", value=0.20)
        self.player.effects["haste_buff"] = MockActiveEffect("HasteBuff", [mod_cast, mod_chan, mod_inst])

        # The bonuses act as extra Alacrity: 2.0 / 1.2, 3.0 / 1.2, and 1.5 / 1.2 = 1.25 rounded up to 1.3
        self.assertAlmostEqual(self.player.calculate_cast_time(2.0), 2.0 / 1.2, places=3)
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0), 2.5, places=3)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5), 1.3)

        # 2. Test numeric stat IDs (256, 257, 274) using canonical decimal fractions
        mod_cast_num = Modifier(stat="256", value=0.20, is_percent=True)
        mod_chan_num = Modifier(stat="257", value=0.20, is_percent=True)
        mod_inst_num = Modifier(stat="274", value=0.20, is_percent=True)
        self.player.effects["haste_buff"] = MockActiveEffect("HasteBuffNum", [mod_cast_num, mod_chan_num, mod_inst_num])

        self.assertAlmostEqual(self.player.calculate_cast_time(2.0), 2.0 / 1.2, places=3)
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0), 2.5, places=3)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5), 1.3)

        # 3. Test targeting support: modifier targeting only specific ability
        target_mod = Modifier(
            stat="STAT_cbt_spell_casting_reduction_percentage",
            value=0.50,
            targets=["abl.sorcerer.lightning_strike"],
        )
        self.player.effects["targeted_buff"] = MockActiveEffect("TargetedBuff", [target_mod])

        matching_abl = SimpleNamespace(fqn="abl.sorcerer.lightning_strike", tags=frozenset())
        other_abl = SimpleNamespace(fqn="abl.sorcerer.crushing_darkness", tags=frozenset())

        # Lightning Strike gets 50% + 20% = 70% extra Alacrity -> 2.0 / 1.7
        self.assertAlmostEqual(self.player.calculate_cast_time(2.0, ability=matching_abl), 2.0 / 1.7, places=3)
        # Crushing Darkness only gets the global 20% -> 2.0 / 1.2
        self.assertAlmostEqual(self.player.calculate_cast_time(2.0, ability=other_abl), 2.0 / 1.2, places=3)


    def test_stat_rtg_spell_haste_recalculation(self):
        """STAT_rtg_spell_haste (ID 255) adds flat Alacrity Rating, recalculating stats and Alacrity CDR."""
        self.player.base_stats["Alacrity Rating"] = 0.0
        self.player.recalculate_stats()
        self.assertEqual(self.player.stats["Alacrity Rating"], 0.0)
        self.assertAlmostEqual(self.player.stats["Alacrity"], 0.0)

        # 1. Apply Alacrity Adrenal buff (+1000 flat rating) using named stat
        adrenal_mod = Modifier(stat="STAT_rtg_spell_haste", value=1000.0)
        self.player.effects["adrenal_alacrity"] = MockActiveEffect("AdrenalAlacrity", [adrenal_mod])
        self.player.recalculate_stats()

        self.assertEqual(self.player.stats["Alacrity Rating"], 1000.0)
        self.assertGreater(self.player.stats["Alacrity"], 0.0)

        # 2. Apply on-use relic (+1200 flat rating) using integer ID "255"
        relic_mod = Modifier(stat="255", value=1200.0)
        self.player.effects["relic_alacrity"] = MockActiveEffect("RelicAlacrity", [relic_mod])
        self.player.recalculate_stats()

        # Both flat bonuses stack: 1000 + 1200 = 2200 rating
        self.assertEqual(self.player.stats["Alacrity Rating"], 2200.0)
        self.assertGreater(self.player.stats["Alacrity"], 0.05)

if __name__ == "__main__":
    unittest.main()
