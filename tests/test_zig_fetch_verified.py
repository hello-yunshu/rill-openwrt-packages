"""Bounded download policy for the experimental Zig gate.

These tests exercise the retry/backoff, HTTP/1.1 fallback and digest
enforcement without touching the network.
"""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import fetch_verified as fetch


def runner(content=b"artifact", codes=None, calls=None):
    def run(url, output, connect_timeout, max_time, http1):
        if calls is not None:
            calls.append(http1)
        code = codes.pop(0) if codes else 0
        if code == 0:
            Path(output).write_bytes(content)
        return code
    return run


class FetchPolicyTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="rill-fetch-"))
        self.output = self.directory / "archive.tar.zst"
        self.digest = hashlib.sha256(b"artifact").hexdigest()

    def fetch(self, **overrides):
        values = dict(url="https://downloads.openwrt.org/x", output=self.output,
                      sha256=self.digest, attempts=4, connect_timeout=20, max_time=60,
                      max_size=None, http1=False, label="test")
        values.update(overrides)
        return fetch.fetch(**values)

    def test_success_moves_into_place_atomically(self):
        with patch.object(fetch, "_run_curl", runner()), patch.object(fetch, "_sleep") as sleep:
            result = self.fetch()
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(self.output.read_bytes(), b"artifact")
        self.assertFalse(self.output.with_name(self.output.name + ".part").exists())
        sleep.assert_not_called()

    def test_transient_failure_retries_with_backoff(self):
        delays = []
        with patch.object(fetch, "_run_curl", runner(codes=[7, 0])), \
                patch.object(fetch, "_sleep", side_effect=delays.append):
            result = self.fetch()
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(delays, [2])

    def test_http2_protocol_error_falls_back_to_http1(self):
        calls = []
        with patch.object(fetch, "_run_curl", runner(codes=[92, 0], calls=calls)), \
                patch.object(fetch, "_sleep"):
            result = self.fetch()
        self.assertEqual(calls, [False, True])
        self.assertTrue(result["http1"])

    def test_http1_fallback_is_sticky_for_later_failures(self):
        calls = []
        with patch.object(fetch, "_run_curl", runner(codes=[92, 16, 0], calls=calls)), \
                patch.object(fetch, "_sleep"):
            self.fetch()
        self.assertEqual(calls, [False, True, True])

    def test_digest_mismatch_never_lands_and_is_cleaned(self):
        wrong = hashlib.sha256(b"other").hexdigest()
        with patch.object(fetch, "_run_curl", runner()), patch.object(fetch, "_sleep"):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 does not match"):
                self.fetch(sha256=wrong, attempts=2)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_name(self.output.name + ".part").exists())

    def test_exhausted_attempts_are_bounded_and_cleaned(self):
        delays = []
        with patch.object(fetch, "_run_curl", runner(codes=[28] * 10)), \
                patch.object(fetch, "_sleep", side_effect=delays.append):
            with self.assertRaisesRegex(RuntimeError, "giving up after 3 attempts"):
                self.fetch(attempts=3)
        self.assertEqual(delays, [2, 4])
        self.assertFalse(self.output.with_name(self.output.name + ".part").exists())

    def test_backoff_is_capped(self):
        delays = []
        with patch.object(fetch, "_run_curl", runner(codes=[56] * 6)), \
                patch.object(fetch, "_sleep", side_effect=delays.append):
            with self.assertRaises(RuntimeError):
                self.fetch(attempts=6)
        self.assertEqual(delays, [2, 4, 8, 16, 30])

    def test_size_limit_and_empty_payload_are_rejected(self):
        with patch.object(fetch, "_run_curl", runner(b"0123456789")), patch.object(fetch, "_sleep"):
            with self.assertRaisesRegex(ValueError, "above the 5 byte limit"):
                self.fetch(max_size=5)
        self.assertFalse(self.output.exists())
        with patch.object(fetch, "_run_curl", runner(b"", codes=[0] * 2)), patch.object(fetch, "_sleep"):
            with self.assertRaisesRegex(RuntimeError, "empty"):
                self.fetch(attempts=2)

    def test_https_and_digest_format_are_enforced(self):
        with self.assertRaisesRegex(ValueError, "absolute https"):
            self.fetch(url="http://downloads.openwrt.org/x")
        with self.assertRaisesRegex(ValueError, "sha256"):
            self.fetch(sha256="ABC")
        with self.assertRaisesRegex(ValueError, "attempts"):
            self.fetch(attempts=0)

    def test_cli_maps_the_http11_flag_without_a_broken_attribute(self):
        calls = {}

        def fake_fetch(url, output, sha256, attempts, connect_timeout, max_time,
                       max_size, http1, label):
            calls.update(url=url, http1=http1, sha256=sha256)

        argv = ["fetch_verified.py", "--url", "https://downloads.openwrt.org/x",
                "--output", str(self.output), "--sha256", self.digest, "--http1.1"]
        with patch.object(sys, "argv", argv), patch.object(fetch, "fetch", side_effect=fake_fetch):
            self.assertEqual(fetch.main(), 0)
        self.assertTrue(calls["http1"])
        self.assertEqual(calls["sha256"], self.digest)

    def test_cli_reports_failures_as_non_zero(self):
        argv = ["fetch_verified.py", "--url", "http://insecure.example/x",
                "--output", str(self.output)]
        with patch.object(sys, "argv", argv):
            self.assertEqual(fetch.main(), 1)

    def test_curl_command_keeps_tls_and_bounds(self):
        recorded = {}

        def capture(command):
            recorded["command"] = command
            return 22

        with patch.object(fetch.subprocess, "run", side_effect=lambda command: recorded.update(command=command) or type("C", (), {"returncode": 22})()), \
                patch.object(fetch, "_sleep"):
            with self.assertRaises(RuntimeError):
                self.fetch(attempts=1)
        command = recorded["command"]
        self.assertIn("--proto", command)
        self.assertIn("=https", command)
        self.assertIn("--connect-timeout", command)
        self.assertIn("--max-time", command)
        self.assertNotIn("--insecure", command)
        self.assertNotIn("-k", command)


if __name__ == "__main__":
    unittest.main()
