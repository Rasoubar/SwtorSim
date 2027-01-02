import unittest
from unittest.mock import MagicMock

from src.swtorsim.combat_math import calculate_base_damage, handle_modifiers
from src.swtorsim.entities import Player
from src.swtorsim.events import ResourceTick
from src.swtorsim.modifiers import Modifier
from src.swtorsim.resources import EnergyPool, StandardPool, HeatPool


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


class TestWeaponDamageAndRegen(unittest.TestCase):
    def setUp(self):
        self.player = Player("TestHero")
        self.player.level = 80
        self.player.stats = {
            "Standard_health": 10000,
            "Main_hand_min": 1000.0,
            "Main_hand_max": 1000.0,
            "Off_hand_min": 0.0,
            "Off_hand_max": 0.0,
            "M_Bonus_Damage": 500.0,
            "R_Bonus_Damage": 500.0,
            "F_Bonus_Damage": 500.0,
            "T_Bonus_Damage": 500.0,
            "Alacrity": 0.0,
        }

    def test_weapon_base_damage_modifier_melee(self):
        """Single Saber Mastery (413 / STAT_cbt_base_weapon_damage_modifier_percentage) scales weapon damage."""
        action_data = {
            "ability_fqn": "abl.sith_warrior.vicious_slash",
            "amp": 0.0,
            "coeff": 1.0,
            "shp_min": 0.1,
            "shp_max": 0.1,
            "tags": ["melee"],
        }
        # Without buff:
        # weapon = 1000, coeff * bonus = 500, shp * std_hp = 1000 -> Total = 2500
        unbuffed = calculate_base_damage(self.player, action_data, attack_type=1)
        self.assertEqual(unbuffed, 2500)

        # Apply Single Saber Mastery (+20% weapon damage)
        mod = Modifier(stat="413", value=0.20, is_percent=True)
        self.player.effects["single_saber_mastery"] = MockActiveEffect("SSM", [mod])

        # With buff:
        # weapon = 1000 * 1.2 = 1200, coeff * bonus = 500, shp * std_hp = 1000 -> Total = 2700
        buffed = calculate_base_damage(self.player, action_data, attack_type=1)
        self.assertEqual(buffed, 2700)

        # Via handle_modifiers
        dummy = MagicMock()
        dummy.effects = {}
        dummy.hp_ratio = 1.0
        modifiers = handle_modifiers(self.player, dummy, action_data)
        self.assertAlmostEqual(modifiers["base_weapon_damage_modifier"], 0.20)
        buffed_via_hit = calculate_base_damage(self.player, action_data, attack_type=1, modifiers=modifiers)
        self.assertEqual(buffed_via_hit, 2700)

    def test_weapon_base_damage_does_not_affect_force(self):
        """Force attacks do not use weapon damage and are unaffected by stat 413."""
        action_data = {
            "ability_fqn": "abl.sith_inquisitor.force_lightning",
            "amp": 0.0,
            "coeff": 1.0,
            "shp_min": 0.1,
            "shp_max": 0.1,
            "tags": ["force"],
        }
        unbuffed = calculate_base_damage(self.player, action_data, attack_type=3)

        mod = Modifier(stat="STAT_cbt_base_weapon_damage_modifier_percentage", value=0.20, is_percent=True)
        self.player.effects["single_saber_mastery"] = MockActiveEffect("SSM", [mod])

        buffed = calculate_base_damage(self.player, action_data, attack_type=3)
        self.assertEqual(unbuffed, buffed)

    def test_force_regen_flat_and_percentage(self):
        """Force regen correctly incorporates flat (140) and percentage (275) modifiers."""
        self.player.resource = StandardPool(pool_type="Force", max_value=100.0, base_regen=8.0)

        # Baseline: 8.0 force/s
        rate = self.player.calculate_resource_regen(base_rate=8.0, pool_type="Force")
        self.assertAlmostEqual(rate, 8.0)

        # Add flat bonus (+2.0 force/s)
        mod_flat = Modifier(stat="140", value=2.0, is_percent=False)
        self.player.effects["flat_force"] = MockActiveEffect("FlatForce", [mod_flat])
        rate_flat = self.player.calculate_resource_regen(base_rate=8.0, pool_type="Force")
        self.assertAlmostEqual(rate_flat, 10.0)

        # Add percentage bonus (+20% force regen, e.g. Polarity Shift / Mental Alacrity)
        mod_pct = Modifier(stat="STAT_cbt_force_force_regen_rate_modifier_percentage", value=0.20, is_percent=True)
        self.player.effects["pct_force"] = MockActiveEffect("PctForce", [mod_pct])
        # 8.0 * (1 + 0.20) + 2.0 = 9.6 + 2.0 = 11.6
        rate_both = self.player.calculate_resource_regen(base_rate=8.0, pool_type="Force")
        self.assertAlmostEqual(rate_both, 11.6)

    def test_tech_energy_regen_flat_and_percentage(self):
        """Tech/Energy regen correctly incorporates flat (142) and percentage (276) modifiers."""
        self.player.resource = EnergyPool(pool_type="Energy", max_value=100.0, base_regen=5.0)

        # Baseline: at 100 energy, top bracket regen is 5.0
        base_bracket = self.player.resource.get_current_regen_rate()
        self.assertEqual(base_bracket, 5.0)
        rate = self.player.calculate_resource_regen(base_rate=base_bracket, pool_type="Energy")
        self.assertAlmostEqual(rate, 5.0)

        # Stim Boost (+10% energy regen, ID 276)
        mod_stim = Modifier(stat="276", value=0.10, is_percent=True)
        self.player.effects["stim_boost"] = MockActiveEffect("StimBoost", [mod_stim])
        rate_stim = self.player.calculate_resource_regen(base_rate=base_bracket, pool_type="Energy")
        self.assertAlmostEqual(rate_stim, 5.5)

        # Sniper Volley (+2.0 flat energy/sec, ID 142)
        mod_volley = Modifier(stat="STAT_cbt_tech_energy_regen_rate", value=2.0, is_percent=False)
        self.player.effects["sniper_volley"] = MockActiveEffect("SniperVolley", [mod_volley])
        # 5.0 * (1 + 0.10) + 2.0 = 5.5 + 2.0 = 7.5
        rate_both = self.player.calculate_resource_regen(base_rate=base_bracket, pool_type="Energy")
        self.assertAlmostEqual(rate_both, 7.5)

    def test_resource_tick_resolution_generates_scaled_energy(self):
        """ResourceTick event generates energy scaled by player buffs and Alacrity."""
        self.player.resource = EnergyPool(pool_type="Energy", max_value=100.0, base_regen=5.0)
        self.player.resource.current_value = 80.0  # Top bracket (5.0 base)
        self.player.stats["Alacrity"] = 0.10  # +10% Alacrity

        # Add Stim Boost (+10% energy regen)
        mod = Modifier(stat="276", value=0.10, is_percent=True)
        self.player.effects["stim_boost"] = MockActiveEffect("StimBoost", [mod])

        tick = ResourceTick(self.player)
        sim = MagicMock()
        sim.schedule_relative = MagicMock()

        # Each tick gives 5.0 * 1.10 (Stim Boost) * 1.10 (Alacrity) = 6.05, always 1.0 s apart
        tick.resolve(sim)
        self.assertAlmostEqual(self.player.resource.current_value, 80.0 + 6.05, places=4)
        sim.schedule_relative.assert_called_once()
        delay, event = sim.schedule_relative.call_args.args
        self.assertAlmostEqual(delay, 1.0)
        self.assertIs(event, tick)

    def test_resource_tick_is_one_second_and_alacrity_scales_the_amount(self):
        """At 15.5% Alacrity: Force +9.24 and Heat -5.775 / -3.465 / -2.31 per tick, every 1.0 s."""
        self.player.effects.clear()
        cases = [
            (StandardPool(pool_type="Force", max_value=100.0, base_regen=8.0), 10.0, 19.24),
            (HeatPool(), 30.0, 24.225),
            (HeatPool(), 60.0, 56.535),
            (HeatPool(), 90.0, 87.69),
        ]
        for pool, start, expected in cases:
            with self.subTest(pool=pool.pool_type, start=start):
                self.player.resource = pool
                pool.current_value = start
                self.player.stats["Alacrity"] = 0.155
                sim = MagicMock()
                ResourceTick(self.player).resolve(sim)
                self.assertAlmostEqual(pool.current_value, expected, places=4)
                self.assertAlmostEqual(sim.schedule_relative.call_args.args[0], 1.0)


if __name__ == "__main__":
    unittest.main()
