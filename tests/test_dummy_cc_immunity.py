"""The training dummy is immune to the crowd-control tags its in-game buff grants (snare, root, stun, ...)."""

import unittest

from src.swtorsim.abilities import Effect
from src.swtorsim.entities import DUMMY_IMMUNITY_TAGS, Dummy, Entity


def _persistent_effect(tags):
    return Effect(number=2, entry=True, duration=2.0, name="Slowed (Force)", tags=list(tags))


class TestDummyCcImmunity(unittest.TestCase):
    def test_dummy_starts_with_all_granted_tags(self):
        dummy = Dummy("Target Dummy", 1_000_000)
        expected = {
            "tag.abl.debuff." + t
            for t in ("banish", "knockdown", "physics", "root", "snare", "sleep",
                      "stun", "blind", "fear", "lift", "hindered")
        }
        self.assertEqual(DUMMY_IMMUNITY_TAGS, expected)
        self.assertEqual(dummy.immunities, expected)

    def test_snare_effect_is_rejected_on_dummy(self):
        dummy = Dummy("Target Dummy", 1_000_000)
        effect = _persistent_effect(["tag.abl.debuff.snare", "tag.abl.dispel_type.force"])
        self.assertTrue(dummy.is_immune_to_effect(effect))
        effect.execute(None, None, dummy)
        self.assertEqual(len(dummy.effects), 0)

    def test_non_cc_debuff_is_not_rejected(self):
        dummy = Dummy("Target Dummy", 1_000_000)
        effect = _persistent_effect(["tag.abl.debuff.damage_over_time", "tag.abl.debuff.armor_reduced"])
        self.assertFalse(dummy.is_immune_to_effect(effect))

    def test_instances_do_not_share_the_immunity_set(self):
        first = Dummy("A", 1)
        second = Dummy("B", 1)
        first._base_immunities.add("tag.abl.debuff.interrupt")
        self.assertNotIn("tag.abl.debuff.interrupt", second.immunities)
        self.assertNotIn("tag.abl.debuff.interrupt", DUMMY_IMMUNITY_TAGS)

    def test_other_entities_have_no_base_immunities(self):
        entity = Entity("Assassin")
        self.assertEqual(entity.immunities, set())
        self.assertFalse(entity.is_immune_to_effect(_persistent_effect(["tag.abl.debuff.snare"])))


if __name__ == "__main__":
    unittest.main()
