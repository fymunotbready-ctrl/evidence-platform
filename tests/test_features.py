import os
import unittest

from modules import features


class NonSecurityFlagTests(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.pop("EP_ENABLE_NON_SECURITY_MODULES", None)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("EP_ENABLE_NON_SECURITY_MODULES", None)
        else:
            os.environ["EP_ENABLE_NON_SECURITY_MODULES"] = self.old

    def test_default_is_off(self):
        self.assertFalse(features.non_security_enabled())
        self.assertEqual(features.require_non_security(), 2)

    def test_explicit_opt_in(self):
        os.environ["EP_ENABLE_NON_SECURITY_MODULES"] = "1"
        self.assertTrue(features.non_security_enabled())
        self.assertIsNone(features.require_non_security())


if __name__ == "__main__":
    unittest.main()
