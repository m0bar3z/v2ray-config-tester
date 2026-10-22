"""Prove that working, dead and invalid configs receive different verdicts."""

import unittest

from test_support import LocalProxyTestCase
import tester


class SelfTests(LocalProxyTestCase):
    def test_live_local_proxy_reaches_local_target(self):
        result = tester.test_config(self.env.good, self.env.target, timeout=5, want_exit_ip=False)
        self.assertTrue(result.ok, result.message)
        self.assertEqual(result.http_code, 204)
        self.assertIsNotNone(result.time_total)

    def test_closed_proxy_port_fails(self):
        result = tester.test_config(self.env.dead, self.env.target, timeout=2, want_exit_ip=False)
        self.assertFalse(result.ok)

    def test_invalid_reality_key_fails(self):
        result = tester.test_config(self.env.bad_reality, self.env.target, timeout=2, want_exit_ip=False)
        self.assertFalse(result.ok)
        self.assertIn(result.stage, ("parse", "config"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
