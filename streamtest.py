"""Check live bulk delivery using controlled probes and a real HTTP connection."""

import http.client
import json
import threading
import unittest
from unittest.mock import patch

import server
import tester


class StreamingTests(unittest.TestCase):
    def setUp(self):
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=3)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.connection.close)
        self.available = patch.object(tester, "xray_available", return_value=True)
        self.available.start()
        self.addCleanup(self.available.stop)

    def request(self, payload):
        self.connection.request("POST", "/api/bulk", json.dumps(payload),
                                {"Content-Type": "application/json"})
        return self.connection.getresponse()

    def test_fast_result_and_duplicates_arrive_before_first_slow_probe(self):
        release = threading.Event()
        slow_finished = threading.Event()

        def probe(uri, *args, **kwargs):
            if uri == "socks://slow":
                release.wait(5)
                slow_finished.set()
                return tester.TestResult(False, "request", "slow failure")
            return tester.TestResult(True, "done", "reachable", remark="سریع", time_total=0.02)

        with patch.object(tester, "test_config", side_effect=probe) as mocked:
            try:
                response = self.request({"uris": ["socks://slow", "socks://fast", "socks://fast"],
                                         "stream": True, "exit_ip": False})
                self.assertEqual(response.status, 200)
                self.assertIn("application/x-ndjson", response.getheader("Content-Type"))
                self.assertEqual(json.loads(response.readline())["type"], "start")
                first = json.loads(response.readline())
                second = json.loads(response.readline())
                self.assertEqual([first["index"], second["index"]], [1, 2])
                self.assertTrue(first["result"]["ok"])
                self.assertEqual(first["result"]["remark"], "سریع")
                self.assertEqual(second["done"], 2)
                self.assertFalse(slow_finished.is_set(), "a slow earlier config blocked live results")
            finally:
                release.set()
            rest = [json.loads(line) for line in response]
            self.assertEqual(rest[0]["index"], 0)
            self.assertFalse(rest[0]["result"]["ok"])
            self.assertEqual(rest[-1], {"type": "done", "ok": True, "total": 3,
                                        "working": 2, "skipped": 0})
            self.assertEqual(mocked.call_count, 2, "duplicate links must be probed once")

    def test_json_clients_keep_input_order_and_progress_reaches_total(self):
        progress = []
        uris = ["socks://first", "socks://second", "socks://first"]
        with patch.object(tester, "test_config", return_value=tester.TestResult(True, "done", "ok")):
            results = tester.test_many(uris, progress=lambda done, total: progress.append((done, total)))
            self.assertEqual(progress[-1], (3, 3))
            self.assertIsNot(results[0], results[2])
            response = self.request({"uris": uris})
            self.assertIn("application/json", response.getheader("Content-Type"))
            data = json.loads(response.read())
            self.assertEqual([row["uri"] for row in data["results"]], uris)
            self.assertEqual(data["working"], 3)

    def test_validation_errors_are_json_before_stream_starts(self):
        response = self.request({"text": "not a config", "stream": True})
        self.assertEqual(response.status, 400)
        self.assertIn("application/json", response.getheader("Content-Type"))
        self.assertFalse(json.loads(response.read())["ok"])

    def test_skipped_lines_are_reported(self):
        with patch.object(tester, "test_config", return_value=tester.TestResult(False, "parse", "invalid")):
            response = self.request({"text": "socks://bad\njunk", "stream": True})
            events = [json.loads(line) for line in response]
            self.assertEqual(events[0]["skipped"], 1)
            self.assertFalse(events[1]["result"]["ok"])
            self.assertEqual(events[-1]["working"], 0)
            self.assertEqual(events[-1]["skipped"], 1)

    def test_stream_errors_follow_completed_results(self):
        release = threading.Event()

        def probe(uri, *args, **kwargs):
            if uri == "socks://error":
                release.wait(5)
                raise RuntimeError("private traceback details")
            return tester.TestResult(True, "done", "ok")

        with patch.object(tester, "test_config", side_effect=probe):
            try:
                response = self.request({"uris": ["socks://error", "socks://fast"], "stream": True})
                self.assertEqual(json.loads(response.readline())["type"], "start")
                self.assertTrue(json.loads(response.readline())["result"]["ok"])
            finally:
                release.set()
            events = [json.loads(line) for line in response]
            self.assertEqual(events, [{"type": "error", "message": "internal server error"}])


if __name__ == "__main__":
    unittest.main(verbosity=2)
