import json
import os
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.combat_math import calculate_base_damage, handle_modifiers
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.modifiers import Modifier


LIVE_PARSED = ROOT / "data" / "extractor" / "live" / "parsed"


def _load_ability(rel_path: str) -> Ability:
    data = json.loads((LIVE_PARSED / rel_path).read_text(encoding="utf-8"))
    return Ability(AbilityBlueprint.from_dict(data))


class TestRuthlessDemolitionTactical(unittest.TestCase):
    """Verifies abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_burst_01 (Ruthless Demolition)."""

    def _make_player(self, name: str = "MadnessSorc") -> Player:
        player = Player(name=name)
        player.level = 80
        player.resource.max_value = 600.0
        player.resource.current = 600.0
        player.base_stats.update(
            {
                "Mastery": 10000.0,
                "Power": 5000.0,
                "Force Power": 3000.0,
                "Critical Rating": 2000.0,
                "Alacrity Rating": 2054.0,
                "Accuracy Rating": 2694.0,
                "Standard_health": 100000.0,
            }
        )
        player.recalculate_stats()
        return player

    def _register_and_equip_tactical(self, player: Player, sim: Simulation, abilities: list[Ability]):
        tactical = _load_ability("abl/itm/tactical/sow/inq_con/sorc_sage/mad_bal/dmg_burst_01.json")
        for abl in [tactical, *abilities]:
            player.ability_db[abl.fqn] = abl
            player.ability_db[abl.name] = abl
        for entry_id in tactical.entry_effect_ids:
            tactical.execute_effect(entry_id, player, player, sim)
        player.recalculate_stats()
        return tactical

    def test_targeted_force_damage_bonus_applies_to_demolish_only(self):
        """Passive stat 129 (+20% STAT_cbt_force_damage_bonus) scales Demolish F_Bonus_Damage only."""
        sim = Simulation()
        player = self._make_player()
        dummy = Dummy(name="TargetDummy", hp=1000000)
        demo = _load_ability("abl/sith_inquisitor/skill/madness/demolish.json")
        leech = _load_ability("abl/sith_inquisitor/skill/madness/force_leech.json")

        # Base unscaled F_Bonus_Damage = (10000*0.20 + 5000*0.23) + (3000*0.23) = 3840.0
        self.assertAlmostEqual(player.stats["F_Bonus_Damage"], 3840.0, places=2)

        demo_action = {
            "attack_type": 3,
            "damage_type": 1,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.1,
            "shp_max": 0.1,
            "ability_fqn": demo.fqn,
            "tags": list(demo.tags),
        }
        leech_action = {
            "attack_type": 3,
            "damage_type": 4,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.1,
            "shp_max": 0.1,
            "ability_fqn": leech.fqn,
            "tags": list(leech.tags),
        }

        mods_before = handle_modifiers(player, dummy, demo_action, damage_type=1)
        self.assertAlmostEqual(mods_before["bonus_damage_pct"], 0.0, places=6)
        base_before = calculate_base_damage(player, demo_action, 3, modifiers=mods_before)
        # 1.0 * 3840 + 0.1 * 100000 = 13840
        self.assertEqual(base_before, 13840)

        self._register_and_equip_tactical(player, sim, [demo, leech])

        # Demolish receives +20% F_Bonus_Damage: 3840 * 1.20 = 4608 -> 14608
        mods_after = handle_modifiers(player, dummy, demo_action, damage_type=1)
        self.assertAlmostEqual(mods_after["bonus_damage_pct"], 0.20, places=5)
        base_after = calculate_base_damage(player, demo_action, 3, modifiers=mods_after)
        self.assertEqual(base_after, 14608)

        # Unrelated Force ability (Force Leech) is unaffected
        leech_mods = handle_modifiers(player, dummy, leech_action, damage_type=4)
        self.assertAlmostEqual(leech_mods["bonus_damage_pct"], 0.0, places=6)
        self.assertEqual(calculate_base_damage(player, leech_action, 3, modifiers=leech_mods), 13840)

    def test_targeted_force_damage_bonus_combines_additively_with_untargeted_pool(self):
        """Targeted stat 129 (+20%) adds to untargeted F_Bonus_Damage_PCT (+5% -> 1.25x unscaled)."""
        sim = Simulation()
        player = self._make_player()
        dummy = Dummy(name="TargetDummy", hp=1000000)
        demo = _load_ability("abl/sith_inquisitor/skill/madness/demolish.json")

        # Add untargeted +5% Force bonus damage buff
        buff = SimpleNamespace(
            name="UnnaturalMight",
            is_expired=False,
            get_effective_modifiers=lambda: [Modifier(stat="STAT_cbt_force_damage_bonus", value=0.05, is_percent=True)],
        )
        player.effects["unnatural_might"] = buff
        self._register_and_equip_tactical(player, sim, [demo])

        # Untargeted F_Bonus_Damage = 3840 * 1.05 = 4032.0
        self.assertAlmostEqual(player.stats["F_Bonus_Damage"], 4032.0, places=2)
        self.assertAlmostEqual(player.stats["F_Bonus_Damage_Multiplier"], 1.05, places=6)

        demo_action = {
            "attack_type": 3,
            "damage_type": 1,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
            "ability_fqn": demo.fqn,
            "tags": list(demo.tags),
        }
        mods = handle_modifiers(player, dummy, demo_action, damage_type=1)
        base_dmg = calculate_base_damage(player, demo_action, 3, modifiers=mods)
        # 3840 * (1.05 + 0.20) = 4800
        self.assertEqual(base_dmg, 4800)

    def test_polarity_shift_proc_resets_leech_makes_instant_and_consumes(self):
        """Demolish under Polarity Shift grants Mystic's Ruthlessness (10s), resets Leech CD, makes it instant."""
        sim = Simulation()
        player = self._make_player()
        dummy = Dummy(name="TargetDummy", hp=1000000)
        demo = _load_ability("abl/sith_inquisitor/skill/madness/demolish.json")
        leech = _load_ability("abl/sith_inquisitor/skill/madness/force_leech.json")
        ps = _load_ability("abl/sith_inquisitor/polarity_shift.json")
        self._register_and_equip_tactical(player, sim, [demo, leech, ps])

        buff_key = "abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_burst_01:2"

        # 1. Demolish WITHOUT Polarity Shift should not trigger the proc
        player.cooldowns[leech.name] = sim.current_time + 12.0
        demo.cast(player, dummy, sim)
        sim.run_timed(3.0)
        self.assertNotIn(buff_key, player.effects)
        self.assertIn(leech.name, player.cooldowns)

        # 2. Demolish WITH Polarity Shift triggers Mystic's Ruthlessness
        player.cooldowns.clear()
        player.resource.current = 600.0
        player.cooldowns[leech.name] = sim.current_time + 12.0
        self.assertTrue(ps.cast(player, player, sim))
        if sim.current_time < player.next_gcd:
            sim.current_time = player.next_gcd
        self.assertTrue(demo.cast(player, dummy, sim))
        sim.run_timed(sim.current_time + 3.0)

        self.assertIn(buff_key, player.effects)
        self.assertAlmostEqual(player.effects[buff_key].duration, 10.0, places=4)
        self.assertNotIn(leech.name, player.cooldowns)
        self.assertEqual(player.calculate_cast_time(1.5, ability=leech), 0.0)

        # 3. Casting Force Leech is instant and consumes Mystic's Ruthlessness
        self.assertTrue(leech.cast(player, dummy, sim))
        self.assertIsNone(player.active_cast)
        self.assertNotIn(buff_key, player.effects)
        self.assertGreater(player.calculate_cast_time(1.5, ability=leech), 0.0)

    def test_instant_demolish_under_polarity_shift_triggers_proc(self):
        """Instant Demolish (e.g., via Wrath) under Polarity Shift still triggers Mystic's Ruthlessness."""
        sim = Simulation()
        player = self._make_player()
        dummy = Dummy(name="TargetDummy", hp=1000000)
        demo = _load_ability("abl/sith_inquisitor/skill/madness/demolish.json")
        leech = _load_ability("abl/sith_inquisitor/skill/madness/force_leech.json")
        ps = _load_ability("abl/sith_inquisitor/polarity_shift.json")
        self._register_and_equip_tactical(player, sim, [demo, leech, ps])

        wrath = ActiveEffect(
            fqn="wrath",
            name="Wrath",
            duration=10.0,
            modifiers=[Modifier(stat="62", value=-1.0, is_percent=True, targets=(demo.fqn,))],
        )
        player.effects["wrath"] = wrath
        ps.cast(player, player, sim)
        player.cooldowns[leech.name] = sim.current_time + 12.0

        self.assertEqual(player.calculate_cast_time(2.0, ability=demo), 0.0)
        demo.cast(player, dummy, sim)

        buff_key = "abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_burst_01:2"
        self.assertIn(buff_key, player.effects)
        self.assertNotIn(leech.name, player.cooldowns)
        self.assertEqual(player.calculate_cast_time(1.5, ability=leech), 0.0)

    def test_sage_mirror_vanquish_mental_alacrity_force_serenity(self):
        """Balance Sage mirror: Vanquish +20% stat 129, Mental Alacrity proc, Force Serenity reset/instant."""
        sim = Simulation()
        sage = self._make_player(name="BalanceSage")
        dummy = Dummy(name="TargetDummy", hp=1000000)
        vanq = _load_ability("abl/jedi_consular/skill/balance/vanquish.json")
        ser = _load_ability("abl/jedi_consular/skill/balance/force_serenity.json")
        ma = _load_ability("abl/jedi_consular/mental_alacrity.json")
        self._register_and_equip_tactical(sage, sim, [vanq, ser, ma])

        vanq_action = {
            "attack_type": 3,
            "damage_type": 1,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
            "ability_fqn": vanq.fqn,
            "tags": list(vanq.tags),
        }
        mods = handle_modifiers(sage, dummy, vanq_action, damage_type=1)
        self.assertAlmostEqual(mods["bonus_damage_pct"], 0.20, places=5)
        self.assertEqual(calculate_base_damage(sage, vanq_action, 3, modifiers=mods), 4608)

        ma.cast(sage, sage, sim)
        sage.cooldowns[ser.name] = sim.current_time + 12.0
        vanq.cast(sage, dummy, sim)
        sim.run_timed(3.0)

        buff_key = "abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_burst_01:3"
        self.assertIn(buff_key, sage.effects)
        self.assertAlmostEqual(sage.effects[buff_key].duration, 10.0, places=4)
        self.assertNotIn(ser.name, sage.cooldowns)
        self.assertEqual(sage.calculate_cast_time(1.5, ability=ser), 0.0)

        self.assertTrue(ser.cast(sage, dummy, sim))
        self.assertNotIn(buff_key, sage.effects)


if __name__ == "__main__":
    unittest.main()
