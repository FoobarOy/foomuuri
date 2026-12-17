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
