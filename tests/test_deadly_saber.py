import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.abilities import Ability, AbilityBlueprint, handle_damage_action
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.events import DamageHit
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = ROOT / "tests" / "fixtures" / "run_config" / "Hatred.json"
LIVE_PARSED = ROOT / "data" / "extractor" / "live" / "parsed"
DEADLY_SABER_PATH = (
    ROOT
    / "data"
    / "extractor"
    / "live"
    / "parsed"
    / "abl"
    / "sith_warrior"
    / "skill"
    / "annihilation"
    / "deadly_saber.json"
)


class DeadlySaberTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        import random
        random.seed(42)
        config = load_run_config(str(RUN_CONFIG_PATH))
        inputs = load_from_run_config(config)
        self.sim, self.player, self.target = prepare_simulation(
            inputs.rotation_config,
            inputs.stats_config,
            inputs.loadout_blueprints,
            config.dummy_hp,
            inputs.debuff_module,
        )
        # Unsubscribe relic triggers so stat surges don't distort pure stack scaling math
        for event, subs in self.sim.triggers._listeners.items():
            self.sim.triggers._listeners[event] = [
                s for s in subs if "relic" not in getattr(s.get("ability"), "fqn", "").lower()
            ]
        self.blueprint = AbilityBlueprint.from_file(DEADLY_SABER_PATH)
        self.deadly_saber = Ability(self.blueprint)
        self.player.ability_db[self.deadly_saber.fqn] = self.deadly_saber

    def test_deadly_saber_charges_and_stack_scaling(self):
        """Verifies that Deadly Saber applies 3 charges, consumes 1 charge per melee attack,
        applies and increases Bleeding stacks, and scales damage linearly with stack count."""
        # 1. Cast Deadly Saber
        self.deadly_saber.cast(self.player, self.target, self.sim)

        self_buff = None
        for key, eff in self.player.effects.items():
            if any("deadly_saber" in t for t in getattr(eff, "tags", ())):
                self_buff = eff
                break

        self.assertIsNotNone(self_buff, "Deadly Saber buff should be present on caster")
        self.assertEqual(self_buff.stacks, 3, "Deadly Saber should start with 3 charges")

        recorded_damage = []
        original_log = self.sim.tracker.log_damage

        def record_damage(name, amount, is_crit, target, time, *args, **kwargs):
            if "Bleeding" in name or "Deadly Saber" in name:
                recorded_damage.append((time, name, amount, is_crit))
            original_log(name, amount, is_crit, target, time, *args, **kwargs)

        self.sim.tracker.log_damage = record_damage

        # Helper to simulate a melee attack landing
        def do_melee_hit(time):
            self.sim.current_time = time
            hit = DamageHit(
                self.player,
                self.target,
                {
                    "attack_type": 1,  # melee weapon attack
                    "damage_type": 1,
                    "coeff": 1.0,
                    "shp_min": 0.1,
                    "shp_max": 0.1,
                    "amp": 0.0,
                    "hand": "main",
                },
                "Melee Strike",
                tags={"tag.abl.melee_attack", "tag.abl.weapon_attack"},
            )
            hit.resolve(self.sim)

        # 2. First Melee Hit at t=0.0s
        do_melee_hit(0.0)

        # Self buff should have lost 1 charge (now 2)
        self.assertEqual(self_buff.stacks, 2, "Deadly Saber charges should decrement to 2")

        # Target should have bleed at 1 stack
        bleed_eff = self.target.effects.get("Bleeding (Deadly Saber)")
        self.assertIsNotNone(bleed_eff, "Bleeding (Deadly Saber) should be on target")
        self.assertEqual(bleed_eff.stacks, 1, "Bleeding should have 1 stack")
        self.assertTrue(bleed_eff.scales_with_stacks, "Bleeding should have scales_with_stacks=True")

        # on_apply should have triggered 1 hit
        self.assertEqual(len(recorded_damage), 1, "First hit should trigger 1 bleed tick")
        dmg_1_stack = recorded_damage[0][2]

        # 3. Second Melee Hit at t=1.1s (past the 1.0s ICD)
        do_melee_hit(1.1)

        bleed_eff = self.target.effects.get("Bleeding (Deadly Saber)")
        self.assertEqual(self_buff.stacks, 1, "Deadly Saber charges should decrement to 1")
        self.assertEqual(bleed_eff.stacks, 2, "Bleeding should have 2 stacks")
        self.assertEqual(len(recorded_damage), 2, "Second hit should trigger on_stack_charge_increased tick")
        dmg_2_stacks = recorded_damage[1][2]

        # 4. Third Melee Hit at t=2.2s (past 1.0s ICD)
        do_melee_hit(2.2)

        bleed_eff = self.target.effects.get("Bleeding (Deadly Saber)")
        self.assertEqual(self_buff.stacks, 0, "Deadly Saber charges should reach 0")
        self.assertTrue(self_buff.is_expired, "Deadly Saber self-buff should be expired at 0 charges")
        self.assertEqual(bleed_eff.stacks, 3, "Bleeding should reach max 3 stacks")
        self.assertEqual(len(recorded_damage), 3, "Third hit should trigger on_stack_charge_increased tick")
        dmg_3_stacks = recorded_damage[2][2]

        # Verify damage scaling: 2 stacks ~ 2x 1 stack, 3 stacks ~ 3x 1 stack (allowing for non-crit/crit variation)
        ratio_2 = dmg_2_stacks / dmg_1_stack
        ratio_3 = dmg_3_stacks / dmg_1_stack

        # If crits occurred, normalize:
        crit_1 = recorded_damage[0][3]
        crit_2 = recorded_damage[1][3]
        crit_3 = recorded_damage[2][3]

        if not crit_1 and not crit_2:
            self.assertAlmostEqual(ratio_2, 2.0, delta=0.1, msg=f"2 stacks damage ({dmg_2_stacks}) should be ~2x 1 stack ({dmg_1_stack})")
        if not crit_1 and not crit_3:
            self.assertAlmostEqual(ratio_3, 3.0, delta=0.1, msg=f"3 stacks damage ({dmg_3_stacks}) should be ~3x 1 stack ({dmg_1_stack})")

        # 5. Let simulation run to next periodic tick at t=2.2 + 3.0 = 5.2s
        self.sim.run_timed(duration=5.5, target=self.target)
        self.assertGreaterEqual(len(recorded_damage), 4, "Should have received a periodic DotTick at 3 stacks")
        dmg_tick = recorded_damage[3][2]
        crit_tick = recorded_damage[3][3]
        if not crit_1 and not crit_tick:
            ratio_tick = dmg_tick / dmg_1_stack
            self.assertAlmostEqual(ratio_tick, 3.0, delta=0.3, msg=f"Periodic tick at 3 stacks should be ~3x 1-stack damage")

    def _hit_contexts(self, fqn_path):
        """Casts the ability and returns the on_damage_dealt contexts of its weapon hits."""
        ability = Ability(AbilityBlueprint.from_file(LIVE_PARSED / fqn_path))
        contexts = []
        dispatch = self.sim.triggers.dispatch

        def record(event, sim, ctx, *args, **kwargs):
            if event == "on_damage_dealt" and ctx.get("attack_type") == 1:
                contexts.append(ctx)
            return dispatch(event, sim, ctx, *args, **kwargs)

        self.sim.triggers.dispatch = record
        self.sim.queue.clear()
        self.sim.pre_combat_runner = None
        self.assertTrue(ability.cast(self.player, self.target, self.sim))
        self.sim.run_until(self.sim.current_time + 1.6)
        return contexts

    def test_ravage_uses_one_charge(self):
        """Ravage's hits land on effect ticks but are direct melee hits: the first uses a charge, the rest fall
        inside the 1 s rate limit."""
        self.deadly_saber.cast(self.player, self.target, self.sim)
        buff = next(e for e in self.player.effects.values() if "tag.abl.sith_warrior.deadly_saber" in e.tags)
        self._hit_contexts("abl/sith_warrior/ravage.json")
        self.assertEqual(buff.stacks, 2)
        self.assertEqual(self.target.effects["Bleeding (Deadly Saber)"].stacks, 1)

    def test_weapon_hits_on_ticks_are_direct(self):
        for path in (
            "abl/sith_warrior/ravage.json",
            "abl/sith_warrior/mad_dash.json",
            "abl/jedi_knight/blade_barrage.json",
            "abl/jedi_knight/blade_blitz.json",
        ):
            with self.subTest(path):
                self.setUp()
                contexts = self._hit_contexts(path)
                self.assertTrue(contexts)
                for ctx in contexts:
                    self.assertFalse(ctx["is_periodic"])
                    self.assertEqual(ctx["weapon_mode"], 2)

    def test_damage_over_time_ticks_stay_periodic(self):
        """The bleed's own ticks and a weapon hit on an effect tagged as periodic damage are still periodic."""
        seen = []
        original = DamageHit.resolve

        def record(hit, sim):
            seen.append(hit.action_data["is_periodic"])
            return original(hit, sim)

        DamageHit.resolve = record
        try:
            for action, tags in (
                ({"action_type": "damage", "attack_type": 3, "coeff": 0.2, "amp": 0.0}, ()),
                ({"action_type": "damage", "attack_type": 1, "hand": "main", "coeff": 0.2, "amp": 0.0},
                 ("tag.abl.sith_warrior.periodic_damage",)),
            ):
                while not handle_damage_action(
                    self.sim, self.player, self.target, action, "Tick", 0.0,
                    context={"is_periodic": True, "effect_tags": tags},
                ):
                    pass  # missed: roll again
        finally:
            DamageHit.resolve = original
        self.assertEqual(seen, [True, True])



if __name__ == "__main__":
    unittest.main()
