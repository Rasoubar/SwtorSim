import unittest
from pathlib import Path

from src.swtorsim.entities import Player, Dummy
from src.swtorsim.effects import ActiveEffect, Modifier
from src.swtorsim.requirements import validate_all, check_caster_buff_stacks, get_caster_buff_stacks


class TestRotationStackRequirements(unittest.TestCase):
    def setUp(self):
        self.player = Player(name="TestHero")
        self.dummy = Dummy(name="TargetDummy", hp=100000)

    def test_get_caster_buff_stacks_missing(self):
        """Returns 0 if effect is not present or expired."""
        self.assertEqual(get_caster_buff_stacks(self.player, "Recklessness"), 0)

    def test_direct_key_lookup_and_comparisons(self):
        """Tests stack validation using exact dict keys and various comparison operators."""
        eff = ActiveEffect(
            name="Recklessness",
            fqn="eff.sith_inquisitor.recklessness",
            stacks=2,
            max_stacks=2,
            initial_stacks=2,
        )
        self.player.effects["Recklessness"] = eff

        # Default gte comparison
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 2}}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 1}}, self.player, self.dummy))
        self.assertFalse(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 3}}, self.player, self.dummy))

        # Explicit comparisons
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 2, "comparison": "eq"}}, self.player, self.dummy))
        self.assertFalse(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 1, "comparison": "eq"}}, self.player, self.dummy))

        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 2, "comparison": "lte"}}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 3, "comparison": "<="}}, self.player, self.dummy))

        # Mathematical operator aliases
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "stacks": 2, "operator": ">="}}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Recklessness", "count": 2, "operator": "=="}}, self.player, self.dummy))

    def test_alias_keys_and_list_syntax(self):
        """The rule has one key (old alias keys are rejected) and accepts list syntax."""
        eff = ActiveEffect(
            name="Static Charge",
            fqn="eff.sith_inquisitor.static_charge",
            stacks=3,
            max_stacks=3,
        )
        self.player.effects["static_charge"] = eff

        for removed_alias in ("caster_has_buff_stacks", "caster_buff_charges"):
            with self.subTest(alias=removed_alias), self.assertRaises(KeyError):
                validate_all({removed_alias: {"name": "Static Charge", "stacks": 3}}, self.player, self.dummy)

        # List / tuple shorthand syntax
        self.assertTrue(validate_all({"caster_buff_stacks": ["Static Charge", 3]}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": ["Static Charge", 2]}, self.player, self.dummy))
        self.assertFalse(validate_all({"caster_buff_stacks": ["Static Charge", 4]}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": ["Static Charge", 3, "=="]}, self.player, self.dummy))

    def test_tag_matching(self):
        """Tests matching stacks by effect tags."""
        eff = ActiveEffect(
            name="Mystery Buff",
            fqn="eff.mystery",
            tags=["tag.abl.force_charge"],
            stacks=4,
            max_stacks=5,
        )
        self.player.effects["mystery_buff"] = eff

        self.assertTrue(validate_all({"caster_buff_stacks": {"tags": ["tag.abl.force_charge"], "stacks": 4}}, self.player, self.dummy))
        self.assertFalse(validate_all({"caster_buff_stacks": {"tags": ["tag.abl.force_charge"], "stacks": 5}}, self.player, self.dummy))

    def test_expired_buff_ignored(self):
        """Expired buff should be treated as 0 stacks."""
        eff = ActiveEffect(
            name="Temporary Power",
            fqn="eff.temp_power",
            stacks=3,
            is_expired=True,
        )
        self.player.effects["Temporary Power"] = eff

        self.assertEqual(get_caster_buff_stacks(self.player, "Temporary Power"), 0)
        self.assertFalse(validate_all({"caster_buff_stacks": {"name": "Temporary Power", "stacks": 1}}, self.player, self.dummy))
        self.assertTrue(validate_all({"caster_buff_stacks": {"name": "Temporary Power", "stacks": 0, "comparison": "eq"}}, self.player, self.dummy))


if __name__ == "__main__":
    unittest.main()
