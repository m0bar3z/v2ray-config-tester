"""Exercise four concurrent workers through real local Xray instances."""

from concurrent.futures import ThreadPoolExecutor
import unittest

from test_support import LocalProxyTestCase
import tester


class ConcurrencyTests(LocalProxyTestCase):
    def test_twelve_probes_with_four_workers(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(tester.test_config, self.env.good, self.env.target,
                                   timeout=5, want_exit_ip=False) for _ in range(12)]
            results = [future.result() for future in futures]
        for index, result in enumerate(results):
            with self.subTest(probe=index):
                self.assertTrue(result.ok, result.message)
                self.assertEqual(result.http_code, 204)


if __name__ == "__main__":
    unittest.main(verbosity=2)
