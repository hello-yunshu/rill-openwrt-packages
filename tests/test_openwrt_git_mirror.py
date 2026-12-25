#!/usr/bin/env python3
"""Tests for OpenWrt-compatible git mirror archive normalization."""

from __future__ import annotations

import io
import tarfile
import unittest

from scripts.openwrt_git_mirror import _force_root_longlink_headers


class LonglinkNormalizationTests(unittest.TestCase):
    def test_gnu_longname_header_uses_root_and_valid_checksum(self):
        payload = b"x"
        raw_buffer = io.BytesIO()
        with tarfile.open(fileobj=raw_buffer, mode="w", format=tarfile.GNU_FORMAT) as archive:
            info = tarfile.TarInfo("a" * 120)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
        raw = raw_buffer.getvalue()
        self.assertEqual(raw[156:157], b"L")

        normalized = _force_root_longlink_headers(raw)
        header = normalized[:512]
        self.assertEqual(header[265:269], b"root")
        self.assertEqual(header[297:301], b"root")
        checksum_block = bytearray(header)
        stored = int(bytes(header[148:156]).split(b"\0", 1)[0].strip(), 8)
        checksum_block[148:156] = b"        "
        self.assertEqual(stored, sum(checksum_block))

        with tarfile.open(fileobj=io.BytesIO(normalized), mode="r:") as archive:
            self.assertEqual(archive.getmember("a" * 120).size, len(payload))


if __name__ == "__main__":
    unittest.main()
