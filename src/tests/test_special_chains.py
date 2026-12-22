"""Unit tests for dual-stack special chain rule generation."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


class TestSpecialChainIpFamily(unittest.TestCase):
    """Test ipv4/ipv6 keyword enforcement in output_rule_section_no_header."""

    @staticmethod
    def _render(rules, section='prerouting'):
        """Render rules in an isolated OUT buffer and return emitted lines."""
        buf: list[str] = []
        with (
            mock.patch.object(
                foomuuri, 'CONFIG', copy.deepcopy(foomuuri.CONFIG)
            ),
            mock.patch.object(
                foomuuri, 'INTERNAL', copy.deepcopy(foomuuri.INTERNAL)
            ),
            mock.patch.object(foomuuri, 'OUT', buf),
        ):
            foomuuri.output_rule_section_no_header(rules, section)
        return buf

    def test_ipv4_and_ipv6_keywords_emit_meta_nfproto_when_needed(self):
        """Dual-stack matchers with ipv4/ipv6 get meta nfproto guard."""
        rules = [
            foomuuri.Rule(oifname='eth0', ipv4=True, statement='masquerade'),
            foomuuri.Rule(
                protocol='tcp', dport='80', ipv6=True, statement='drop'
            ),
            foomuuri.Rule(ipv6=True, statement='accept'),
            foomuuri.Rule(iifname='eth4', ipv4=True, mss='1004'),
            foomuuri.Rule(
                protocol='tcp', dport='53', ipv4=True, statement='notrack'
            ),
            foomuuri.Rule(
                protocol='tcp',
                dport='443',
                ipv4=True,
                ipv6=True,
                statement='drop',
            ),
        ]
        self.assertEqual(
            self._render(rules, 'snat'),
            [
                'meta nfproto ipv4 oifname "eth0" masquerade',
                'meta nfproto ipv6 tcp dport 80 drop',
                'meta nfproto ipv6 accept',
                (
                    'meta nfproto ipv4 iifname "eth4" '
                    'tcp flags syn tcp option maxseg size set 1004'
                ),
                'meta nfproto ipv4 tcp dport 53 notrack',
                'tcp dport 443 drop',
            ],
        )

    def test_family_specific_matchers_omit_redundant_meta_nfproto(self):
        """Rules already tied to ip/ip6/icmp do not duplicate meta nfproto."""
        rules = [
            foomuuri.Rule(saddr='10.0.0.1', ipv4=True, statement='accept'),
            foomuuri.Rule(
                daddr='10.0.0.0/24 2001:db8::/32',
                ipv6=True,
                statement='drop',
            ),
            foomuuri.Rule(protocol='tcp', ipv4=True, statement='drop'),
            foomuuri.Rule(protocol='icmp', ipv4=True, statement='drop'),
            foomuuri.Rule(
                oifname='eth0',
                ipv4=True,
                statement='snat',
                nat_to='192.0.2.1',
            ),
        ]
        self.assertEqual(
            self._render(rules, 'snat'),
            [
                'ip saddr 10.0.0.1 accept',
                'ip6 daddr 2001:db8::/32 drop',
                'ip protocol tcp drop',
                'ip protocol icmp drop',
                'oifname "eth0" snat ip to 192.0.2.1',
            ],
        )

    def test_preserves_repeated_side_effect_rules_while_merging_dual_stack(
        self,
    ):
        """Merge IPv4/IPv6 per rule without dropping later counter/log."""
        rules = [
            foomuuri.Rule(counter='', statement='continue'),
            foomuuri.Rule(protocol='tcp', dport='80', statement='accept'),
            foomuuri.Rule(counter='', statement='continue'),
            foomuuri.Rule(log='MARK', statement='continue'),
            foomuuri.Rule(protocol='tcp', dport='443', statement='drop'),
            foomuuri.Rule(log='MARK', statement='continue'),
        ]
        self.assertEqual(
            self._render(rules, 'prerouting'),
            [
                'counter continue',
                'tcp dport 80 accept',
                'counter continue',
                'log prefix "MARK " level info flags skuid continue',
                'tcp dport 443 drop',
                'log prefix "MARK " level info flags skuid continue',
            ],
        )


def _run_isolated(func, *args, **kwargs):
    """Run an output_* function with isolated CONFIG/INTERNAL/OUT."""
    buf: list[str] = []
    state = copy.deepcopy(foomuuri.INTERNAL)
    state.need_invalid_chain = False
    state.need_smurfs_chain = False
    state.zonemap_loop_check = {}
    with (
        mock.patch.object(foomuuri, 'CONFIG', copy.deepcopy(foomuuri.CONFIG)),
        mock.patch.object(foomuuri, 'INTERNAL', state),
        mock.patch.object(foomuuri, 'OUT', buf),
    ):
        ret = func(*args, **kwargs)
    return buf, ret


class TestCastPreservation(unittest.TestCase):
    """Test multicast/broadcast matchers are preserved in all contexts."""

    _run_isolated = staticmethod(_run_isolated)

    def test_special_chain_preserves_multicast_and_broadcast(self):
        """multicast/broadcast in prerouting/etc. emit fib daddr type."""
        rules = [
            foomuuri.Rule(cast='multicast', statement='drop'),
            foomuuri.Rule(cast='broadcast', statement='notrack'),
            foomuuri.Rule(cast='multicast', ipv6=True, statement='accept'),
        ]
        out, _ = self._run_isolated(
            foomuuri.output_rule_section_no_header, rules, 'prerouting'
        )
        self.assertEqual(
            out,
            [
                'fib daddr type multicast drop',
                'fib daddr type broadcast notrack',
                'meta nfproto ipv6 fib daddr type multicast accept',
            ],
        )

    def test_icmp_zonemap_and_options_preserve_cast(self):
        """output_icmp, output_zonemap, and output_options keep cast."""
        icmp_rules = [
            foomuuri.Rule(
                cast='broadcast',
                protocol='icmp',
                dport='echo-request',
                statement='drop',
            ),
            foomuuri.Rule(
                cast='multicast',
                protocol='icmp',
                dport='echo-request',
                statement='accept',
            ),
        ]
        _, (icmp_lines, before_ct) = self._run_isolated(
            foomuuri.output_icmp, 'public', 'localhost', icmp_rules, 4
        )
        self.assertTrue(before_ct)
        self.assertEqual(
            icmp_lines,
            [
                'fib daddr type broadcast icmp type echo-request drop',
                'fib daddr type multicast icmp type echo-request accept',
                'icmp type echo-request drop',
            ],
        )

        zmap_rules = [
            foomuuri.Rule(cast='multicast', new_dzone='mcast'),
            foomuuri.Rule(
                cast='broadcast',
                protocol='udp',
                dport='67',
                new_dzone='dhcp',
            ),
        ]
        out_zmap, _ = self._run_isolated(
            foomuuri.output_zonemap, zmap_rules, 'public', 'localhost', 4
        )
        self.assertEqual(
            out_zmap,
            [
                'fib daddr type multicast goto public-mcast_4',
                'fib daddr type broadcast udp dport 67 goto public-dhcp_4',
            ],
        )

        opt_rules = [foomuuri.Rule(cast='multicast', mss='1200')]
        out_opt, _ = self._run_isolated(
            foomuuri.output_options, 'public', 'localhost', opt_rules, 4
        )
        self.assertEqual(
            out_opt,
            [
                (
                    'fib daddr type multicast '
                    'tcp flags syn tcp option maxseg size set 1200'
                )
            ],
        )

    def test_zone_conntrack_forward_and_output_preserve_cast(self):
        """-conntrack, forward, and localhost-* chains never strip cast."""
        # 1. -conntrack rules keep fib daddr type and are not dropped
        ct_rules = [
            foomuuri.Rule(
                cast='multicast',
                counter='mcast_cnt',
                statement='continue',
                after_conntrack=False,
            ),
            foomuuri.Rule(
                cast='broadcast',
                protocol='udp',
                dport='68',
                statement='drop',
                after_conntrack=False,
            ),
            foomuuri.Rule(statement='drop'),
        ]
        out_in, _ = self._run_isolated(
            foomuuri.output_zone, [], 'public', 'localhost', ct_rules, 4
        )
        self.assertIn(
            'fib daddr type multicast counter name "mcast_cnt" continue',
            out_in,
        )
        self.assertIn('fib daddr type broadcast udp dport 68 drop', out_in)

        # 2. Forward chain does not leak broadcast rule onto unicast
        fwd_rules = [
            foomuuri.Rule(
                cast='broadcast',
                protocol='udp',
                dport='11430',
                statement='accept',
            ),
            foomuuri.Rule(statement='drop'),
        ]
        out_fwd, _ = self._run_isolated(
            foomuuri.output_zone, [], 'lan', 'public', fwd_rules, 4
        )
        self.assertIn(
            'fib daddr type broadcast udp dport 11430 accept', out_fwd
        )
        self.assertNotIn('udp dport 11430 accept', out_fwd)

        # 3. Outgoing localhost-* chain preserves multicast drop
        out_rules = [
            foomuuri.Rule(cast='multicast', statement='drop'),
            foomuuri.Rule(statement='accept'),
        ]
        out_lo, _ = self._run_isolated(
            foomuuri.output_zone, [], 'localhost', 'public', out_rules, 4
        )
        self.assertIn('fib daddr type multicast drop', out_lo)
        self.assertEqual(out_lo[-2], 'accept')


class TestOutputSpecialChains(unittest.TestCase):
    """Test output_special_chains() naming, collisions, and mark restore."""

    @staticmethod
    def _run(chain_rules, initial_out=None, priority_offset=' + 5'):
        """Run output_special_chains() with isolated state and return OUT."""
        buf: list[str] = list(initial_out or [])
        state = copy.deepcopy(foomuuri.INTERNAL)
        state.priority_offset = priority_offset
        with (
            mock.patch.object(
                foomuuri, 'CONFIG', copy.deepcopy(foomuuri.CONFIG)
            ),
            mock.patch.object(foomuuri, 'INTERNAL', state),
            mock.patch.object(foomuuri, 'OUT', buf),
        ):
            foomuuri.output_special_chains(chain_rules)
        return buf

    def test_priority_offset_not_corrupted_and_collisions_disambiguated(self):
        """Keep mangle + 50 intact and disambiguate colliding chain names."""
        r = [foomuuri.Rule(saddr='10.0.0.1', statement='accept')]
        chain_rules = {
            ('prerouting', 'filter', 'mangle + 5'): r,
            ('prerouting', 'filter', 'mangle + 50'): r,
            ('prerouting', 'filter', 'raw'): r,
            ('prerouting', 'filter', 'raw + 5'): r,
            ('prerouting', 'filter', 'raw + 10'): r,
            ('prerouting', 'filter', 'raw +10'): r,
        }
        out = self._run(chain_rules)
        chains = [line for line in out if line.startswith('chain ')]
        self.assertEqual(
            chains,
            [
                'chain filter_prerouting_mangle {',
                'chain filter_prerouting_mangle_50 {',
                'chain filter_prerouting_raw {',
                'chain filter_prerouting_raw_5 {',
                'chain filter_prerouting_raw_10 {',
                'chain filter_prerouting_raw_10_2 {',
            ],
        )

    def test_output_mark_restore_emitted_once_and_only_in_route_mangle(self):
        """Avoid duplicate mark restore and skip non-route-mangle output."""
        chain_rules = {
            ('output', 'route', 'mangle + 5'): [
                foomuuri.Rule(mark_match='42', statement='accept')
            ],
            ('output', 'filter', 'raw'): [
                foomuuri.Rule(protocol='tcp', dport='53', statement='notrack')
            ],
        }
        out = self._run(
            chain_rules,
            initial_out=['meta mark set 0x2a ct mark set meta mark accept'],
        )
        mangle_start = out.index('chain route_output_mangle {')
        mangle_end = out.index('}', mangle_start)
        mangle_body = out[mangle_start:mangle_end]
        self.assertEqual(mangle_body.count('meta mark set ct mark'), 1)

        raw_start = out.index('chain filter_output_raw {')
        raw_end = out.index('}', raw_start)
        raw_body = out[raw_start:raw_end]
        self.assertNotIn('meta mark set ct mark', raw_body)


class TestZoneMarkRestore(unittest.TestCase):
    """Test meta mark restore in zonemap, options, icmp, and zone chains."""

    _run_isolated = staticmethod(_run_isolated)

    def test_zonemap_options_and_icmp_restore_ct_mark(self):
        """Emit meta mark set ct mark before mark rules in each sub-helper."""
        zmap_out, _ = self._run_isolated(
            foomuuri.output_zonemap,
            [foomuuri.Rule(mark_match='42', new_dzone='dmz')],
            'public',
            'localhost',
            4,
        )
        self.assertEqual(
            zmap_out,
            ['meta mark set ct mark', 'meta mark == 42 goto public-dmz_4'],
        )

        opt_out, _ = self._run_isolated(
            foomuuri.output_options,
            'public',
            'localhost',
            [foomuuri.Rule(mss='1400', mark_match='42')],
            4,
        )
        self.assertEqual(
            opt_out,
            [
                'meta mark set ct mark',
                (
                    'meta mark == 42 '
                    'tcp flags syn tcp option maxseg size set 1400'
                ),
            ],
        )

        _, (icmp_lines, before_ct) = self._run_isolated(
            foomuuri.output_icmp,
            'public',
            'localhost',
            [
                foomuuri.Rule(
                    protocol='icmp',
                    dport='echo-request',
                    mark_match='42',
                    statement='accept',
                )
            ],
            4,
        )
        self.assertTrue(before_ct)
        self.assertEqual(
            icmp_lines,
            [
                'meta mark set ct mark',
                'icmp type echo-request meta mark == 42 accept',
                'icmp type echo-request drop',
            ],
        )

    def test_output_zone_emits_mark_restore_only_once_across_stages(self):
        """Emit meta mark set ct mark once even if multiple stages use mark."""
        zonemap = [foomuuri.Rule(mark_match='1', new_dzone='dmz')]
        rules = [
            foomuuri.Rule(mss='1400', mark_match='2'),
            foomuuri.Rule(
                protocol='icmp',
                dport='echo-request',
                mark_match='3',
                statement='accept',
            ),
            foomuuri.Rule(
                protocol='tcp', dport='22', mark_match='4', statement='accept'
            ),
        ]
        out, _ = self._run_isolated(
            foomuuri.output_zone, zonemap, 'public', 'localhost', rules, 4
        )
        self.assertEqual(out.count('meta mark set ct mark'), 1)
        self.assertLess(
            out.index('meta mark set ct mark'),
            out.index('meta mark == 1 goto public-dmz_4'),
        )
