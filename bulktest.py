"""Exercise the bulk API against local fixtures, starting its server automatically."""

import base64
import json
import unittest
from unittest.mock import patch

import server
from test_support import LocalProxyTestCase
import tester


class BulkTests(LocalProxyTestCase):
    with_api = True

    def post(self, payload):
        return self.env.post({"url": self.env.target, "timeout": 2,
                              "exit_ip": False, **payload})

    def test_mixed_batch_preserves_order_and_skips_junk(self):
        duplicate_name = self.env.good + "-another-name"
        links = [self.env.good, self.env.dead, duplicate_name, self.env.bad_reality]
        text = "\n".join([links[0], links[1], "this is not a config", links[2], links[3]])
        status, data = self.post({"text": text})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 4)
        self.assertEqual(data["skipped"], 1)
        self.assertEqual(data["working"], 2)
        self.assertEqual([row["uri"] for row in data["results"]], links)
        self.assertEqual([row["ok"] for row in data["results"]], [True, False, True, False])

    def test_exact_duplicate_links_are_probed_once(self):
        with patch.object(tester, "test_config", wraps=tester.test_config) as probe:
            status, data = self.post({"uris": [self.env.good, self.env.good]})
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["working"], 2)
        self.assertEqual(probe.call_count, 1)

    def test_single_config_works_through_bulk_endpoint(self):
        status, data = self.post({"text": self.env.good})
        self.assertEqual(status, 200)
        self.assertEqual(data["working"], 1)

    def test_large_batches_are_not_truncated(self):
        # Real proxy coverage lives above; mock probes here to check parsing and
        # serialization of 1,500 links without launching 4,500 Xray processes.
        links = [self.env.good + f"-{index}" for index in range(1500)]
        text = "\n".join(links)
        for label, payload in (
            ("pasted text", {"text": text}),
            ("URI list", {"uris": links}),
            ("base64 subscription", {"text": base64.b64encode(text.encode()).decode()}),
        ):
            with self.subTest(input=label), patch.object(
                tester, "test_config", return_value=tester.TestResult(True, "done", "fixture success")
            ) as probe:
                status, data = self.post(payload)
                self.assertEqual(status, 200)
                self.assertEqual(data["total"], 1500)
                self.assertEqual(data["working"], 1500)
                self.assertEqual([row["uri"] for row in data["results"]], links)
                self.assertEqual(probe.call_count, 1500)

    def test_empty_input_is_rejected(self):
        status, data = self.post({"text": " \n\n "})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_non_http_target_is_rejected(self):
        status, data = self.post({"text": self.env.good, "url": "file:///not-a-target"})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("http", data["message"])

    def test_request_size_limit_is_preserved(self):
        payload = {"text": "x" * server.MAX_BODY}
        self.assertGreater(len(json.dumps(payload).encode()), server.MAX_BODY)
        status, data = self.post(payload)
        self.assertEqual(status, 413)
        self.assertFalse(data["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
