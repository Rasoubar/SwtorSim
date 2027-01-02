"""
tests/test_class_resources.py

Marauder uses a Rage builder pool (starts empty), not the default 100-point Force pool.
"""
import unittest

from src.swtorsim.resources import (
    BuilderPool,
    StandardPool,
    create_resource_pool,
    resource_type_for_class,
)
from src.swtorsim.setup import prepare_simulation


class ClassResourceTests(unittest.TestCase):
    def test_resource_type_for_class(self):
        self.assertEqual(resource_type_for_class("Marauder"), "rage")
        self.assertEqual(resource_type_for_class("marauder"), "rage")
        self.assertEqual(resource_type_for_class("Assassin"), "force")
        self.assertEqual(resource_type_for_class(None), "Force")

    def test_create_rage_pool_is_builder_starting_empty(self):
        pool = create_resource_pool("Rage")
        self.assertIsInstance(pool, BuilderPool)
        self.assertEqual(pool.current_value, 0.0)
        pool.generate(3.0)
        self.assertEqual(pool.current_value, 3.0)

    def test_force_pool_unchanged(self):
        pool = create_resource_pool("Force")
        self.assertIsInstance(pool, StandardPool)
        self.assertEqual(pool.max_value, 100.0)
        self.assertEqual(pool.base_regen, 8.0)
        self.assertEqual(pool.current_value, 100.0)

    def test_prepare_simulation_gives_marauder_a_rage_pool(self):
        _sim, player, _target = prepare_simulation(
            [], {"class_name": "Marauder", "stats": {}}, {}, 1_000_000, {}
        )
        self.assertEqual(player.resource.pool_type, "rage")
        self.assertIsInstance(player.resource, BuilderPool)
        self.assertEqual(player.resource.current_value, 0.0)

    def test_prepare_simulation_keeps_force_for_assassin(self):
        _sim, player, _target = prepare_simulation(
            [], {"class_name": "Assassin", "stats": {}}, {}, 1_000_000, {}
        )
        self.assertEqual(player.resource.pool_type, "force")
        self.assertEqual(player.resource.current_value, 100.0)


if __name__ == "__main__":
    unittest.main()
