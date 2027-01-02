import unittest
from types import SimpleNamespace
from src.swtorsim.abilities import Ability, AbilityBlueprint, Effect
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.modifiers import Modifier


class TestChargeModifiers(unittest.TestCase):
    def setUp(self):
        self.sim = Simulation()
        self.caster = Player("TestAgent")
        self.target = Dummy("TestDummy", hp=1000000)

    def _make_effect(self, name, modifiers, tags=(), caster=None):
        eff = ActiveEffect(
            fqn=name,
            name=name,
            tags=frozenset(tags),
            modifiers=modifiers,
            is_passive=False,
            expires_at=999.0,
        )
        eff.caster_ref = caster
        return eff

    def test_double_laze_max_charges(self):
        """Marksmanship Double Laze: +1 max charge to Laze Target."""
        bp = AbilityBlueprint(
            fqn="abl.agent.laze_target",
            name="Laze Target",
            type="active",
            energy_cost=0.0,
            base_gcd=0.0,
            cooldown=60.0,
            max_charges=1,
            triggers_gcd=False,
        )
        ability = Ability(bp)
        self.assertEqual(ability.max_charges, 1)
        self.assertEqual(ability.charges, 1)

        # Passive granting +1 charge
        mod = Modifier(
            stat="stat_abl_charges_max",
            value=1.0,
            targets=frozenset(["abl.agent.laze_target"]),
        )
        self.caster.effects["double_laze"] = self._make_effect("Double Laze", [mod])

        # Apply charge modifiers to ability
        ability.apply_charge_modifiers(self.caster)
        self.assertEqual(ability.max_charges, 2)
        self.assertEqual(ability.charges, 2)

        # First cast consumes 1 charge -> 1 remaining
        ability.consume_charge(self.caster, self.sim)
        self.assertEqual(ability.charges, 1)
        self.assertTrue(ability.can_cast(self.caster, self.target, self.sim))

        # Second cast consumes 1 charge -> 0 remaining
        ability.consume_charge(self.caster, self.sim)
        self.assertEqual(ability.charges, 0)
        self.assertFalse(ability.can_cast(self.caster, self.target, self.sim))

    def test_improved_targeting_recharge_time(self):
        """Improved Targeting: -15.0s recharge time on Laze Target."""
        bp = AbilityBlueprint(
            fqn="abl.agent.laze_target",
            name="Laze Target",
            type="active",
            energy_cost=0.0,
            base_gcd=0.0,
            cooldown=60.0,
            max_charges=2,
        )
        ability = Ability(bp)

        mod = Modifier(
            stat="stat_abl_charges_recharge_time",
            value=-15.0,
            targets=frozenset(["abl.agent.laze_target"]),
        )
        self.caster.effects["improved_targeting"] = self._make_effect("Improved Targeting", [mod])

        # Case 1: 0% Alacrity -> 60.0 - 15.0 = 45.0s
        self.caster.stats["Alacrity"] = 0.0
        recharge = self.caster.calculate_recharge_time(ability.recharge_time, ability=ability)
        self.assertEqual(recharge, 45.0)

        # Case 2: 10% Alacrity -> 45.0 / 1.10 = 40.909... -> rounded up to nearest tenth = 41.0s
        self.caster.stats["Alacrity"] = 0.10
        recharge = self.caster.calculate_recharge_time(ability.recharge_time, ability=ability)
        self.assertEqual(recharge, 41.0)

    def test_cluster_bombs_stack_expansion(self):
        """Cluster Bombs (+2 max, +2 initial) and Imperial Methodology (+1 max) stack expansion."""
        # Caster has both passives
        mod_cb_max = Modifier(stat="STAT_eff_charges_max", value=2.0, targets=frozenset(["tag.abl.agent.cluster_bombs"]))
        mod_cb_init = Modifier(stat="STAT_eff_charges_initial", value=2.0, targets=frozenset(["tag.abl.agent.cluster_bombs"]))
        mod_im_max = Modifier(stat="STAT_eff_charges_max", value=1.0, targets=frozenset(["tag.abl.agent.cluster_bombs"]))

        self.caster.effects["Cluster Bombs"] = self._make_effect("Cluster Bombs", [mod_cb_max, mod_cb_init])
        self.caster.effects["Imperial Methodology"] = self._make_effect("Imperial Methodology", [mod_im_max])

        # Effect blueprint on an ability
        raw_effect = Effect(
            number=1,
            entry=True,
            name="Cluster Bombs",
            stack_charge={"max": 3, "initial": 3, "scales_with_stack_charge": True},
            tags=["tag.abl.agent.cluster_bombs"],
            duration=30.0,
        )
        dummy_ability = SimpleNamespace(name="Interrogation Probe", blueprint=SimpleNamespace(fqn="abl.agent.interrogation_probe"))

        # Target receives the effect from caster
        applied = ActiveEffect.from_effect(
            ability=dummy_ability,
            effect=raw_effect,
            current_time=0.0,
            caster=self.caster,
            target=self.target,
            sim=self.sim,
        )

        # Base max 3 + 2 (Cluster Bombs) + 1 (Imperial Methodology) = 6
        self.assertEqual(applied.max_stacks, 6)
        # Base initial 3 + 2 (Cluster Bombs) = 5
        self.assertEqual(applied.stacks, 5)

    def test_ward_of_the_continuum_initial_reduction(self):
        """Ward of the Continuum: -5 initial stacks to Dark Ward without reducing max stack capacity."""
        mod = Modifier(
            stat="STAT_eff_charges_initial",
            value=-5.0,
            targets=frozenset(["tag.abl.sith_inquisitor.dark_ward_glance_chance"]),
        )
        self.caster.effects["ward_continuum"] = self._make_effect("Ward of the Continuum", [mod])

        raw_effect = Effect(
            number=1,
            entry=True,
            name="Dark Ward",
            stack_charge={"max": 15, "initial": 15, "scales_with_stack_charge": False},
            tags=["tag.abl.sith_inquisitor.dark_ward_glance_chance"],
            duration=20.0,
        )
        dummy_ability = SimpleNamespace(name="Dark Ward", blueprint=SimpleNamespace(fqn="abl.sith_inquisitor.dark_ward"))

        applied = ActiveEffect.from_effect(
            ability=dummy_ability,
            effect=raw_effect,
            current_time=0.0,
            caster=self.caster,
            target=self.caster,
            sim=self.sim,
        )

        # Max stacks remains 15
        self.assertEqual(applied.max_stacks, 15)
        # Initial stacks reduced: 15 - 5 = 10
        self.assertEqual(applied.stacks, 10)

    def test_charge_restore_event_chain(self):
        """Verifies that consuming a charge schedules recharge and restores charge upon timer finish."""
        bp = AbilityBlueprint(
            fqn="abl.agent.laze_target",
            name="Laze Target",
            type="active",
            energy_cost=0.0,
            base_gcd=0.0,
            cooldown=10.0,
            max_charges=2,
        )
        ability = Ability(bp)
        self.assertEqual(ability.charges, 2)

        # Consume 1 charge at t=0
        ability.consume_charge(self.caster, self.sim)
        self.assertEqual(ability.charges, 1)
        self.assertIsNotNone(ability.active_charge_event)

        # Run simulation for 10.5 seconds
        self.sim.run_timed(10.5)

        # Charge should be restored back to 2/2
        self.assertEqual(ability.charges, 2)
        self.assertIsNone(ability.active_charge_event)


if __name__ == '__main__':
    unittest.main()
