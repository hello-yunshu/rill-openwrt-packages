import unittest

from scripts import openwrt_targets


class OpenWrtTargetsTemplateTests(unittest.TestCase):
    def test_local_copy_carries_shared_template_marker(self):
        self.assertEqual(openwrt_targets.TEMPLATE_VERSION, "1.0.1")
        self.assertEqual(openwrt_targets.TEMPLATE_PROFILE, "runtime-registry")

    def test_cli_helpers_match_metadata(self):
        self.assertEqual(len(openwrt_targets.matrix()), len(openwrt_targets.entries()))
        self.assertGreater(len(openwrt_targets.entries()), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)