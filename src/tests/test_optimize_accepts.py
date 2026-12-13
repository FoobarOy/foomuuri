"""Unit tests for merge_accepts() and optimize_accepts()."""
# pylint: disable=import-error

import unittest
from unittest import mock

import foomuuri


class TestOptimizeAccepts(unittest.TestCase):
    """Test optimize_accepts() and merge_accepts()."""

    @staticmethod
    def _optimize(lines):
        """Run optimize_accepts() on a copy of lines and return result."""
        out = list(lines)
        with mock.patch('foomuuri.OUT', out):
            foomuuri.optimize_accepts()
        return out

    def test_duplicate_ports_deduplicated(self):
        """Overlapping ports across single and set rules are deduplicated."""
        lines = [
            'chain foo {',
            'tcp dport 22 accept',
            'tcp dport { 22, 80 } accept',
            'tcp dport { 80, 443 } accept',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain foo {',
                'tcp dport { 22, 443, 80 } accept',
                'drop',
                '}',
            ],
        )

    def test_single_deduplicated_port_not_wrapped_in_set(self):
        """Deduplicating down to one port outputs single port, not { 22 }."""
        lines = [
            'chain foo {',
            'tcp dport 22 accept',
            'tcp dport { 22 } accept',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain foo {',
                'tcp dport 22 accept',
                'drop',
                '}',
            ],
        )

    def test_ct_helper_does_not_block_merging(self):
        """A ct helper accept does not split surrounding port merges."""
        lines = [
            'chain foo {',
            'tcp dport 21 accept',
            'ct helper "ftp" accept',
            'tcp dport 22 accept',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain foo {',
                'tcp dport { 21, 22 } accept',
                'ct helper "ftp" accept',
                'drop',
                '}',
            ],
        )

    def test_merges_order_and_ranges(self):
        """Merged rules follow MERGES order and keep port ranges intact."""
        lines = [
            'chain foo {',
            'tcp dport 80 accept',
            'udp dport 53 accept',
            'tcp dport 8000-8010 accept',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain foo {',
                'udp dport 53 accept',
                'tcp dport { 80, 8000-8010 } accept',
                'drop',
                '}',
            ],
        )
