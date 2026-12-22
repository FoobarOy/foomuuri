"""Unit tests for conntrack helper rule generation and declarations."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


class TestConntrackHelpers(unittest.TestCase):
    """Test helper attachment, scoping, multi-protocol handling, and output."""

    def setUp(self):
        """Isolate global CONFIG, INTERNAL, and OUT state."""
        self.cfg = copy.deepcopy(foomuuri.CONFIG)
        self.state = copy.deepcopy(foomuuri.INTERNAL)
        self.state.helpers = {}
        self.state.logrates = {}
        self.state.need_invalid_chain = False
        self.state.need_smurfs_chain = False
        self.out: list[str] = []
        self.enterContext(mock.patch('foomuuri.CONFIG', self.cfg))
        self.enterContext(mock.patch('foomuuri.INTERNAL', self.state))
        self.enterContext(mock.patch('foomuuri.OUT', self.out))

    def test_scoped_helper_attaches_inline_without_bypass(self):
        """Helper rule keeps saddr/matchers and emits no bare ct helper."""
        rules = [
            foomuuri.Rule(
                protocol='tcp',
                dport='21',
                saddr='192.0.2.1',
                helper='ftp',
                statement='accept',
            ),
            foomuuri.Rule(
                protocol='tcp',
                dport='2121',
                saddr='192.0.2.2',
                helper='ftp-2121',
                statement='accept',
            ),
        ]
        foomuuri.output_cast('unicast', 'public', 'localhost', rules, 4)
        self.assertEqual(
            self.out,
            [
                (
                    'ip saddr 192.0.2.1 tcp dport 21 '
                    'ct helper set "ftp-tcp" accept'
                ),
                (
                    'ip saddr 192.0.2.2 tcp dport 2121 '
                    'ct helper set "ftp-tcp" accept'
                ),
            ],
        )
        self.assertEqual(self.state.helpers, {'ftp-tcp': ('ftp', 'tcp')})

    def test_drop_reject_notrack_do_not_attach_or_register_helper(self):
        """Dropping/rejecting/notracking a helper macro skips ct helper set."""
        rules = [
            foomuuri.Rule(
                protocol='tcp',
                dport='21',
                saddr='192.0.2.1',
                helper='ftp',
                statement='drop',
            ),
            foomuuri.Rule(
                protocol='tcp',
                dport='21',
                saddr='192.0.2.2',
                helper='ftp',
                statement='reject with icmpx admin-prohibited',
            ),
            foomuuri.Rule(
                protocol='tcp',
                dport='21',
                saddr='192.0.2.3',
                helper='ftp',
                statement='notrack',
            ),
        ]
        foomuuri.output_cast('unicast', 'public', 'localhost', rules, 4)
        self.assertEqual(
            self.out,
            [
                'ip saddr 192.0.2.1 tcp dport 21 drop',
                (
                    'ip saddr 192.0.2.2 tcp dport 21 '
                    'reject with icmpx admin-prohibited'
                ),
                'ip saddr 192.0.2.3 tcp dport 21 notrack',
            ],
        )
        self.assertEqual(self.state.helpers, {})

    def test_helper_ordered_after_rate_limit_and_before_log_and_counter(self):
        """Rate limit runs before ct helper set; counter/log run after it."""
        rule_rate = foomuuri.Rule(
            protocol='tcp',
            dport='21',
            helper='ftp',
            saddr_rate='5/minute',
            saddr_rate_name='_rate_set_1',
            counter='',
            statement='accept',
        )
        stmt = foomuuri.rule_statement('public', 'localhost', rule_rate, 4)
        self.assertEqual(
            stmt,
            'update @_rate_set_1_4 { ip saddr limit rate 5/minute } '
            'ct helper set "ftp-tcp" counter accept',
        )

        for helper_name in ('netbios-ns', 'netbios_ns-137', 'netbios-ns-137'):
            with self.subTest(helper=helper_name):
                rule_log = foomuuri.Rule(
                    protocol='udp',
                    dport='137',
                    helper=helper_name,
                    log='',
                    statement='accept',
                )
                stmt_log = foomuuri.rule_statement(
                    'public', 'localhost', rule_log, 4
                )
                self.assertEqual(
                    stmt_log, 'ct helper set "netbios-ns-udp" jump lograte_1'
                )
        self.assertEqual(
            self.state.helpers['netbios-ns-udp'], ('netbios-ns', 'udp')
        )

    def test_multi_protocol_helper_and_comparison_dport(self):
        """Same helper name on tcp+udp emits two distinct ct helper objects."""
        rules = [
            foomuuri.Rule(
                protocol='tcp',
                dport='5060',
                helper='sip',
                statement='accept',
            ),
            foomuuri.Rule(
                protocol='udp',
                dport='5060',
                helper='sip-5060',
                statement='accept',
            ),
            foomuuri.Rule(
                protocol='udp',
                dport='> 5060',
                helper='sip',
                statement='accept',
            ),
        ]
        foomuuri.output_cast('unicast', 'public', 'localhost', rules, 4)
        self.assertEqual(
            self.out,
            [
                'tcp dport 5060 ct helper set "sip-tcp" accept',
                'udp dport 5060 ct helper set "sip-udp" accept',
                'udp dport > 5060 ct helper set "sip-udp" accept',
            ],
        )

        self.out.clear()
        foomuuri.output_helpers()
        self.assertEqual(
            self.out,
            [
                'ct helper sip-tcp {',
                'type "sip" protocol tcp',
                '}',
                'ct helper sip-udp {',
                'type "sip" protocol udp',
                '}',
            ],
        )

    def test_optimize_accepts_does_not_merge_helper_set_rules(self):
        """A rule with ct helper set must not be merged with plain ports."""
        self.out.extend(
            [
                'chain public-localhost_4 {',
                'tcp dport 22 accept',
                'tcp dport 21 ct helper set "ftp-tcp" accept',
                'tcp dport 80 accept',
                'drop',
                '}',
            ]
        )
        foomuuri.optimize_accepts()
        self.assertEqual(
            self.out,
            [
                'chain public-localhost_4 {',
                'tcp dport 22 accept',
                'tcp dport 21 ct helper set "ftp-tcp" accept',
                'tcp dport 80 accept',
                'drop',
                '}',
            ],
        )

    def test_quoted_helper_name_avoids_macro_expansion(self):
        """Quoting a helper name prevents expanding a same-named macro."""
        config = {
            'macro': [
                ('f:1: ', ['ftp', 'tcp', '21', 'helper', '"ftp"']),
            ],
            'public-localhost': [
                ('f:2: ', ['ftp']),
                ('f:3: ', ['tcp', '>', '1000', 'helper', '"ftp"']),
            ],
        }
        foomuuri.expand_macros(config)
        foomuuri.remove_quotes(config)
        self.assertEqual(
            config['public-localhost'],
            [
                ('f:2: ', ['tcp', '21', 'helper', 'ftp']),
                ('f:3: ', ['tcp', '>', '1000', 'helper', 'ftp']),
            ],
        )
