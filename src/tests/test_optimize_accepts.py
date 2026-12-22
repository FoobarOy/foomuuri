"""Unit tests for merge_accepts() and optimize_accepts()."""
# pylint: disable=import-error

import copy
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
                'tcp dport { 22, 80, 443 } accept',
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

    def test_coalesces_overlapping_port_ranges(self):
        """Overlapping ports/ranges coalesce so anonymous sets stay valid."""
        lines = [
            'chain foo {',
            'udp dport { 3478-3479, 8801-8810 } accept',
            'udp dport { 19302-19309, 3478 } accept',
            'tcp dport 1000-2000 accept',
            'tcp dport 1500-2500 accept',
            'tcp dport 1200 accept',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain foo {',
                'udp dport { 3478-3479, 8801-8810, 19302-19309 } accept',
                'tcp dport 1000-2500 accept',
                'drop',
                '}',
            ],
        )
        # Adjacent single ports stay separate (hash set, not interval)
        self.assertEqual(
            foomuuri.single_or_set('21 22'),
            '{ 21, 22 }',
        )
        # Negated overlapping ranges and mixed uid/gid names coalesce cleanly
        self.assertEqual(
            foomuuri.single_or_set('!= 80 80-90'),
            '!= 80-90',
        )
        self.assertEqual(
            foomuuri.single_or_set('root 1000 1000-2000', quote='non_numeric'),
            '{ "root", 1000-2000 }',
        )
        # Inverted ranges are left untouched for nft/validation to reject
        self.assertEqual(
            foomuuri.single_or_set('500-100 200'),
            '{ 500-100, 200 }',
        )

    def test_side_effect_rules_act_as_barriers(self):
        """Never hoist merged rules above side-effecting/stateful rules."""
        pfx = 'ip saddr 10.0.0.1 tcp dport 80'
        side_effect_rules = (
            f'{pfx} counter accept',
            f'{pfx} counter name "web" accept',
            f'{pfx} log prefix "WEB " level info accept',
            f'{pfx} meta mark set 0x1 ct mark set meta mark accept',
            f'{pfx} meta priority set "1:2" accept',
            f'{pfx} add @banned_4 {{ ip saddr }} accept',
            f'{pfx} update @_rate_0_4 {{ ip saddr limit rate 1/s }} accept',
            f'{pfx} delete @knock_4 {{ ip saddr }} accept',
            f'{pfx} limit rate 5/second accept',
            f'{pfx} tproxy ip to 127.0.0.1:8080 accept',
            f'{pfx} ct count over 5 accept',
            f'{pfx} ct bytes > 1024 accept',
            f'{pfx} meta random < 1000 accept',
            'iif 0 tcp dport 80 accept',
            'tcp dport 80 future_nft_action 1 accept',
        )
        for barrier in side_effect_rules:
            with self.subTest(barrier=barrier):
                lines = [
                    'chain test_4 {',
                    'tcp dport 22 accept',
                    'tcp dport 25 accept',
                    barrier,
                    'tcp dport 80 accept',
                    'tcp dport 443 accept',
                    '}',
                ]
                self.assertEqual(
                    self._optimize(lines),
                    [
                        'chain test_4 {',
                        'tcp dport { 22, 25 } accept',
                        barrier,
                        'tcp dport { 80, 443 } accept',
                        '}',
                    ],
                )

    def test_merges_shared_prefix_suffix_and_drop_reject_blocks(self):
        """Merge shared prefix/suffix port rules for accept/drop/reject."""
        rej = 'reject with icmpx admin-prohibited'
        lines = [
            'chain test_4 {',
            'ip saddr 10.0.0.1 tcp dport 80 accept',
            'ip saddr 10.0.0.2 tcp dport 22 accept',
            'ip saddr 10.0.0.1 tcp dport 443 accept',
            'tcp dport 8080 meta skuid "root" accept',
            'tcp dport 8443 meta skuid "root" accept',
            'tcp dport 135 drop',
            'tcp dport 139 drop',
            'tcp dport 445 drop',
            f'ip saddr 192.0.2.1 tcp dport 25 {rej}',
            f'ip saddr 192.0.2.1 tcp dport 587 {rej}',
            'ip saddr 192.0.2.1 tcp dport 465 reject with tcp reset',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain test_4 {',
                'ip saddr 10.0.0.1 tcp dport { 80, 443 } accept',
                'ip saddr 10.0.0.2 tcp dport 22 accept',
                'tcp dport { 8080, 8443 } meta skuid "root" accept',
                'tcp dport { 135, 139, 445 } drop',
                f'ip saddr 192.0.2.1 tcp dport {{ 25, 587 }} {rej}',
                'ip saddr 192.0.2.1 tcp dport 465 reject with tcp reset',
                '}',
            ],
        )

    def test_quoted_keywords_and_icmp_redirect_stay_pure(self):
        """Quoted side-effect words and icmp redirect are pure matchers."""
        lines = [
            'chain test_4 {',
            'tcp dport 80 meta skuid "counter" accept',
            'tcp dport 443 meta skuid "counter" accept',
            'icmp type redirect accept',
            'icmp type redirect accept',
            'tcp dport 22 accept',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain test_4 {',
                'tcp dport 22 accept',
                'tcp dport { 80, 443 } meta skuid "counter" accept',
                'icmp type redirect accept',
                '}',
            ],
        )

    def test_preserves_multiline_braces_vmaps_negations_and_strips_continue(
        self,
    ):
        """Keep multiline sets, vmaps, != comparisons; drop bare continue."""
        lines = [
            'chain icmp_allow_4 {',
            'icmp type {',
            'destination-unreachable,',
            '} accept',
            'tcp dport 22 accept',
            'continue',
            'tcp dport 80 accept',
            'tcp dport != 23 accept',
            'ct state vmap {',
            'established : accept,',
            '}',
            'accept',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain icmp_allow_4 {',
                'icmp type {',
                'destination-unreachable,',
                '} accept',
                'tcp dport { 22, 80 } accept',
                'tcp dport != 23 accept',
                'ct state vmap {',
                'established : accept,',
                '}',
                'accept',
                '}',
            ],
        )

    def test_drops_redundant_pure_rules_before_matching_bare_verdict(self):
        """Drop pure rules immediately before an unconditional same verdict."""
        lines = [
            'chain localhost-public_4 {',
            'ip protocol igmp ip daddr 224.0.0.22 accept',
            'fib daddr type multicast accept',
            'accept',
            '}',
            'chain d-b_4 {',
            'fib daddr type broadcast drop',
            'drop',
            '}',
            'chain keep_before_log_4 {',
            'fib daddr type { broadcast, multicast } drop',
            'log prefix "DROP " level info',
            'drop',
            '}',
            'chain keep_side_effect_4 {',
            'tcp dport 80 counter accept',
            'accept',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'chain localhost-public_4 {',
                'accept',
                '}',
                'chain d-b_4 {',
                'drop',
                '}',
                'chain keep_before_log_4 {',
                'fib daddr type { broadcast, multicast } drop',
                'log prefix "DROP " level info',
                'drop',
                '}',
                'chain keep_side_effect_4 {',
                'tcp dport 80 counter accept',
                'accept',
                '}',
            ],
        )


class TestDeadChainOmission(unittest.TestCase):
    """Test omitting unused localhost-localhost chains."""

    def test_output_zone2zone_rules_skips_empty_localhost_localhost(self):
        """Skip localhost-localhost unless it has user rules or zonemap ref."""
        cfg = copy.deepcopy(foomuuri.CONFIG)
        state = copy.deepcopy(foomuuri.INTERNAL)
        state.need_invalid_chain = False
        state.need_smurfs_chain = False
        default_rule = foomuuri.Rule(statement='accept')
        extra_rule = foomuuri.Rule(
            protocol='tcp', dport='22', statement='drop'
        )

        # 1. Default-only localhost-localhost without zonemap -> omitted
        out: list[str] = []
        with (
            mock.patch.object(foomuuri, 'CONFIG', cfg),
            mock.patch.object(foomuuri, 'INTERNAL', state),
            mock.patch.object(foomuuri, 'OUT', out),
        ):
            foomuuri.output_zone2zone_rules(
                {('localhost', 'localhost'): [default_rule]}, []
            )
        self.assertEqual(out, [])

        # 2. User rule present -> emitted
        out = []
        with (
            mock.patch.object(foomuuri, 'CONFIG', cfg),
            mock.patch.object(foomuuri, 'INTERNAL', state),
            mock.patch.object(foomuuri, 'OUT', out),
        ):
            foomuuri.output_zone2zone_rules(
                {('localhost', 'localhost'): [extra_rule, default_rule]}, []
            )
        self.assertNotIn('chain localhost-localhost {', out)
        self.assertIn('chain localhost-localhost_4 {', out)
        self.assertIn('chain localhost-localhost_6 {', out)

        # 3. Zonemap targeting localhost -> emitted
        out = []
        zmap = [foomuuri.Rule(new_dzone='localhost')]
        with (
            mock.patch.object(foomuuri, 'CONFIG', cfg),
            mock.patch.object(foomuuri, 'INTERNAL', state),
            mock.patch.object(foomuuri, 'OUT', out),
        ):
            foomuuri.output_zone2zone_rules(
                {('localhost', 'localhost'): [default_rule]}, zmap
            )
        self.assertNotIn('chain localhost-localhost {', out)
        self.assertIn('chain localhost-localhost_4 {', out)
        self.assertIn('chain localhost-localhost_6 {', out)

    def test_output_zone_orders_conntrack_and_icmp_safely(self):
        """Keep -conntrack and non-pure/rate-limited ICMP before ct state."""
        cfg = copy.deepcopy(foomuuri.CONFIG)
        state = copy.deepcopy(foomuuri.INTERNAL)
        state.need_invalid_chain = False
        state.need_smurfs_chain = False

        def render(rules):
            out: list[str] = []
            with (
                mock.patch.object(foomuuri, 'CONFIG', cfg),
                mock.patch.object(foomuuri, 'INTERNAL', state),
                mock.patch.object(foomuuri, 'OUT', out),
            ):
                foomuuri.output_zone([], 'public', 'localhost', rules, 4)
            return out

        # 1. Plain ping + -conntrack: -conntrack -> ct est -> ping -> allow
        out_plain = render(
            [
                foomuuri.Rule(
                    statement='continue',
                    counter='all_in',
                    after_conntrack=False,
                ),
                foomuuri.Rule(
                    protocol='icmp', dport='echo-request', statement='accept'
                ),
            ]
        )
        self.assertLess(
            out_plain.index('counter name "all_in" continue'),
            out_plain.index('ct state established,related accept'),
        )
        self.assertLess(
            out_plain.index('ct state established,related accept'),
            out_plain.index('icmp type echo-request accept'),
        )
        self.assertLess(
            out_plain.index('icmp type echo-request accept'),
            out_plain.index('meta l4proto icmp jump icmp_allow_4'),
        )

        # 2. Rate-limited ping stays before ct established,related accept
        out_rate = render(
            [
                foomuuri.Rule(
                    protocol='icmp',
                    dport='echo-request',
                    saddr_rate='5/second',
                    saddr_rate_name='_rate_set_1',
                    statement='accept',
                ),
            ]
        )
        self.assertLess(
            out_rate.index('icmp type echo-request drop'),
            out_rate.index('ct state established,related accept'),
        )

        # 3. Explicit -conntrack ping stays before ct established,related
        out_no_ct = render(
            [
                foomuuri.Rule(
                    protocol='icmp',
                    dport='echo-request',
                    statement='accept',
                    after_conntrack=False,
                ),
            ]
        )
        self.assertLess(
            out_no_ct.index('icmp type echo-request accept'),
            out_no_ct.index('ct state established,related accept'),
        )


class TestOptimizeFinalRules(unittest.TestCase):
    """Test optimize_final_rules() unreachable-rule pruning."""

    @staticmethod
    def _optimize(lines):
        """Run optimize_final_rules() on a copy of lines and return result."""
        buf = list(lines)
        with mock.patch.object(foomuuri, 'OUT', buf):
            foomuuri.optimize_final_rules()
        return buf

    def test_prunes_multiline_blocks_after_unconditional_verdict(self):
        """Nested { ... } blocks after accept/drop are removed intact."""
        lines = [
            'table inet foomuuri {',
            'chain input {',
            'accept',
            'meta nfproto vmap {',
            'ipv4 : jump public-localhost_4,',
            'ipv6 : jump public-localhost_6',
            '}',
            'icmp type {',
            'destination-unreachable,',
            'time-exceeded',
            '} accept',
            'drop',
            '}',
            'chain after {',
            'drop',
            '}',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'table inet foomuuri {',
                'chain input {',
                'accept',
                '}',
                'chain after {',
                'drop',
                '}',
                '}',
            ],
        )

    def test_ignores_non_chain_blocks_and_nested_lines(self):
        """Do not prune inside maps/sets or on prefix-matching tokens."""
        lines = [
            'map m {',
            'elements = {',
            'accept',
            'other',
            '}',
            '}',
            'chain c {',
            'meta nfproto vmap {',
            'accept : drop,',
            'other : accept',
            '}',
            'drop_custom_rule',
            'reject with icmpx admin-prohibited',
            'unreachable',
            '}',
            'chain zmap {',
            'goto target_4',
            'ct state established,related accept',
            'drop',
            '}',
            'chain ret {',
            'return',
            'drop',
            '}',
        ]
        self.assertEqual(
            self._optimize(lines),
            [
                'map m {',
                'elements = {',
                'accept',
                'other',
                '}',
                '}',
                'chain c {',
                'meta nfproto vmap {',
                'accept : drop,',
                'other : accept',
                '}',
                'drop_custom_rule',
                'reject with icmpx admin-prohibited',
                '}',
                'chain zmap {',
                'goto target_4',
                '}',
                'chain ret {',
                'return',
                '}',
            ],
        )
