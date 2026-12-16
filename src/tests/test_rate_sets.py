"""Unit tests for rate and lograte set output helpers."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


class TestRateAndLograteSets(unittest.TestCase):
    """Test emitting only referenced rate and lograte sets."""

    def setUp(self):
        """Isolate CONFIG, INTERNAL, and OUT."""
        self.cfg = copy.deepcopy(foomuuri.CONFIG)
        self.state = copy.deepcopy(foomuuri.INTERNAL)
        self.state.logrates = {}
        self.out: list[str] = []
        for attr, value in (
            ('CONFIG', self.cfg),
            ('INTERNAL', self.state),
            ('OUT', self.out),
        ):
            self.enterContext(mock.patch.object(foomuuri, attr, value))

    def test_rate_sets_emit_only_referenced_ip_families(self):
        """Emit only IPv4/IPv6 rate sets actually referenced in OUT."""
        r_v4 = foomuuri.Rule(saddr_rate='5/second burst 10')
        r_v6 = foomuuri.Rule(saddr_rate='5/hour burst 10')
        r_unused = foomuuri.Rule(daddr_rate='10/minute')
        r_named_1 = foomuuri.Rule(
            saddr_rate='ct count 4', saddr_rate_name='shared'
        )
        r_named_2 = foomuuri.Rule(
            saddr_rate='ct count 4', saddr_rate_name='shared'
        )
        rules = {('a', 'b'): [r_v4, r_v6, r_unused, r_named_1, r_named_2]}

        foomuuri.assign_rate_names(rules)
        self.assertEqual(r_v4.saddr_rate_name, '_rate_set_1')
        self.assertEqual(r_v6.saddr_rate_name, '_rate_set_2')
        self.assertEqual(r_unused.daddr_rate_name, '_rate_set_3')
        self.assertEqual(r_named_1.saddr_rate_name, 'shared')

        self.out.extend(
            [
                'update @_rate_set_1_4 { ip saddr limit rate 5/s } accept',
                'update @_rate_set_2_6 { ip6 saddr limit rate 5/h } accept',
                'tcp dport 443 add @shared_4 { ip saddr ct count 4 } accept',
            ]
        )
        foomuuri.output_rate_sets(rules)

        self.assertIn('set _rate_set_1_4 {', self.out)
        self.assertNotIn('set _rate_set_1_6 {', self.out)
        self.assertNotIn('set _rate_set_2_4 {', self.out)
        self.assertIn('set _rate_set_2_6 {', self.out)
        self.assertNotIn('set _rate_set_3_4 {', self.out)
        self.assertNotIn('set _rate_set_3_6 {', self.out)
        self.assertEqual(self.out.count('set shared_4 {'), 1)
        self.assertNotIn('set shared_6 {', self.out)

    def test_logrates_emit_only_referenced_lograte_sets(self):
        """Emit _lograte_set_{4,6} only when referenced in OUT or logrates."""
        foomuuri.output_logrates()
        self.assertNotIn('set _lograte_set_4 {', self.out)
        self.assertNotIn('set _lograte_set_6 {', self.out)

        self.state.logrates = {
            'lograte_1': (
                'update @_lograte_set_6 { ip6 saddr limit rate 1/s } log',
                'drop',
            )
        }
        foomuuri.output_logrates()
        self.assertIn('chain lograte_1 {', self.out)
        self.assertNotIn('set _lograte_set_4 {', self.out)
        self.assertIn('set _lograte_set_6 {', self.out)
