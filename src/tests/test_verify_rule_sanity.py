"""Unit tests for verify_rule_sanity()."""
# pylint: disable=import-error

import unittest
from unittest import mock

import foomuuri


class TestVerifyRuleSanity(unittest.TestCase):
    """Test verify_rule_sanity()."""

    def test_default_rule_is_valid(self):
        """Default Rule instance passes sanity checks."""
        self.assertIsNone(
            foomuuri.verify_rule_sanity(foomuuri.Rule(), 'f:1: ')
        )

    def test_empty_string_allowed_keys(self):
        """Keys permitted to have empty-string values pass sanity checks."""
        for key in ('nat_to', 'queue', 'counter', 'log', 'fileline'):
            with self.subTest(key=key):
                rule = foomuuri.Rule(**{key: ''})
                foomuuri.verify_rule_sanity(rule, 'f:1: ')

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_empty_string_disallowed_keys_fail(self, fail_mock):
        """Disallowed keys with empty-string value trigger fail()."""
        for key in (
            'ct_status',
            'daddr',
            'dport',
            'global_rate',
            'helper',
            'iplist_add',
            'log_level',
            'mss',
            'protocol',
            'saddr',
            'sport',
        ):
            with self.subTest(key=key):
                fail_mock.reset_mock()
                rule = foomuuri.Rule(**{key: ''})
                with self.assertRaises(SystemExit):
                    foomuuri.verify_rule_sanity(rule, 'f:1: ')
                fail_mock.assert_called_once_with(
                    f'f:1: "{key}" without value is not valid'
                )

    def test_single_word_keys_valid(self):
        """Single-word values are accepted for single-word fields."""
        rule = foomuuri.Rule(
            protocol='tcp',
            dport='21',
            helper='ftp-21',
            counter='my_counter',
            mss='1400',
            saddr_rate='3/second',
            saddr_rate_name='sr_name',
            daddr_rate='3/second',
            daddr_rate_name='dr_name',
            saddr_daddr_rate='3/second',
            saddr_daddr_rate_name='sdr_name',
        )
        self.assertIsNone(foomuuri.verify_rule_sanity(rule, 'f:1: '))

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_single_word_keys_reject_spaces(self, fail_mock):
        """Multi-word values fail for single-word fields."""
        for key in (
            'counter',
            'daddr_rate_name',
            'helper',
            'mss',
            'saddr_daddr_rate_name',
            'saddr_rate_name',
        ):
            with self.subTest(key=key):
                fail_mock.reset_mock()
                rule = foomuuri.Rule(**{key: 'two words'})
                with self.assertRaises(SystemExit):
                    foomuuri.verify_rule_sanity(rule, 'f:2: ')
                fail_mock.assert_called_once_with(
                    f'f:2: "{key}" must be single word: two words'
                )

    def test_iplist_actions_valid(self):
        """Valid 'saddr @name' and 'daddr @name' iplist actions pass."""
        for key in ('iplist_add', 'iplist_update', 'iplist_delete'):
            for value in ('saddr @blocked', 'daddr @allowed'):
                with self.subTest(key=key, value=value):
                    rule = foomuuri.Rule(**{key: value})
                    foomuuri.verify_rule_sanity(rule, 'f:1: ')

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_iplist_actions_invalid_fail(self, fail_mock):
        """Malformed iplist_add/update/delete values trigger fail()."""
        bad_values = (
            'saddr@blocked',
            'saddr blocked',
            'saddr @a @b',
            'other @blocked',
            '@blocked',
        )
        for key in ('iplist_add', 'iplist_update', 'iplist_delete'):
            for value in bad_values:
                with self.subTest(key=key, value=value):
                    fail_mock.reset_mock()
                    rule = foomuuri.Rule(**{key: value})
                    with self.assertRaises(SystemExit):
                        foomuuri.verify_rule_sanity(rule, 'f:3: ')
                    fail_mock.assert_called_once_with(
                        f'f:3: "{key}" must be addrtype and iplist name: '
                        f'{value}'
                    )

    def test_rate_values_valid_and_burst_packets_normalized(self):
        """Valid packet, byte and ct count rates pass; bare burst gets unit."""
        valid_rates = (
            ('3/second', '3/second'),
            ('3/minute burst 5', '3/minute burst 5 packets'),
            ('over 10/hour burst 20', 'over 10/hour burst 20 packets'),
            ('5/second burst 10 packets', '5/second burst 10 packets'),
            ('over 5/second burst 1 packets', 'over 5/second burst 1 packets'),
            ('10 mbytes/second', '10 mbytes/second'),
            (
                '500 kbytes/minute burst 1000 kbytes',
                '500 kbytes/minute burst 1000 kbytes',
            ),
            ('over 100 bytes/hour', 'over 100 bytes/hour'),
            (
                'over 10 mbytes/second burst 12000 kbytes',
                'over 10 mbytes/second burst 12000 kbytes',
            ),
            ('ct count 8', 'ct count 8'),
            ('ct count over 8', 'ct count over 8'),
        )
        for key in (
            'global_rate',
            'saddr_rate',
            'daddr_rate',
            'saddr_daddr_rate',
        ):
            for raw, expected in valid_rates:
                with self.subTest(key=key, raw=raw):
                    rule = foomuuri.Rule(**{key: raw})
                    foomuuri.verify_rule_sanity(rule, 'f:1: ')
                    self.assertEqual(rule[key], expected)

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_rate_values_invalid_fail(self, fail_mock):
        """Invalid rate syntax triggers fail() for all rate fields."""
        bad_rates = (
            '3/day',
            'abc/second',
            '3/second burst 5 bytes',
            '10 gbytes/second',
            '10 mbytes/second burst 5 packets',
            'ct count',
            'ct count over',
            'over ct count 8',
        )
        for key in (
            'global_rate',
            'saddr_rate',
            'daddr_rate',
            'saddr_daddr_rate',
        ):
            for value in bad_rates:
                with self.subTest(key=key, value=value):
                    fail_mock.reset_mock()
                    rule = foomuuri.Rule(**{key: value})
                    with self.assertRaises(SystemExit):
                        foomuuri.verify_rule_sanity(rule, 'f:4: ')
                    fail_mock.assert_called_once_with(
                        f'f:4: Invalid "{key}" value: {value}'
                    )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_missing_required_companion_fields_fail(self, fail_mock):
        """Dependent fields fail when their prerequisite field is missing."""
        cases = (
            ('protocol', 'sport', {'sport': '1024'}),
            ('protocol', 'dport', {'dport': '80'}),
            ('protocol', 'helper', {'helper': 'ftp-21'}),
            ('dport', 'helper', {'protocol': 'tcp', 'helper': 'ftp-21'}),
            ('saddr_rate', 'saddr_rate_name', {'saddr_rate_name': 'r1'}),
            ('saddr_rate', 'saddr_rate_mask', {'saddr_rate_mask': '24'}),
            ('daddr_rate', 'daddr_rate_name', {'daddr_rate_name': 'r2'}),
            ('daddr_rate', 'daddr_rate_mask', {'daddr_rate_mask': '24'}),
            (
                'saddr_daddr_rate',
                'saddr_daddr_rate_name',
                {'saddr_daddr_rate_name': 'r3'},
            ),
            (
                'saddr_daddr_rate',
                'saddr_daddr_rate_mask',
                {'saddr_daddr_rate_mask': '24'},
            ),
        )
        for basic, extra, kwargs in cases:
            with self.subTest(basic=basic, extra=extra):
                fail_mock.reset_mock()
                rule = foomuuri.Rule(**kwargs)
                with self.assertRaises(SystemExit):
                    foomuuri.verify_rule_sanity(rule, 'f:5: ')
                fail_mock.assert_called_once_with(
                    f'f:5: "{extra}" without "{basic}" is not valid'
                )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_invalid_helper_name_fails(self, fail_mock):
        """Reject malformed helper names while accepting simple and legacy."""
        for ok in (
            'ftp',
            'ftp-21',
            'netbios-ns',
            'netbios_ns',
            'netbios_ns-137',
            'netbios-ns-137',
        ):
            rule = foomuuri.Rule(protocol='tcp', dport='21', helper=ok)
            foomuuri.verify_rule_sanity(rule, 'f:6: ')
        fail_mock.assert_not_called()

        for bad in (
            'ftp-',
            '-21',
            'ftp-21-extra',
            'netbios-ns-',
            'netbios-ns-137-extra',
            'ftp;drop',
        ):
            with self.subTest(helper=bad):
                fail_mock.reset_mock()
                rule = foomuuri.Rule(protocol='tcp', dport='21', helper=bad)
                with self.assertRaises(SystemExit):
                    foomuuri.verify_rule_sanity(rule, 'f:6: ')
                fail_mock.assert_called_once_with(
                    f'f:6: Invalid helper name: {bad}'
                )

    def test_nat_statements_with_address_and_non_nat_without_address(self):
        """NAT statements pass with nat_to; non-NAT statements need no addr."""
        for statement in ('snat', 'dnat', 'snat_prefix', 'dnat_prefix'):
            with self.subTest(statement=statement):
                rule = foomuuri.Rule(statement=statement, nat_to='10.0.0.1')
                foomuuri.verify_rule_sanity(rule, 'f:1: ')
        for statement in ('accept', 'drop', 'reject', 'masquerade'):
            with self.subTest(statement=statement):
                rule = foomuuri.Rule(statement=statement)
                foomuuri.verify_rule_sanity(rule, 'f:1: ')

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_nat_statements_without_address_fail(self, fail_mock):
        """snat/dnat/snat_prefix/dnat_prefix fail without nat_to address."""
        for statement in ('snat', 'dnat', 'snat_prefix', 'dnat_prefix'):
            for nat_to in (None, ''):
                with self.subTest(statement=statement, nat_to=nat_to):
                    fail_mock.reset_mock()
                    rule = foomuuri.Rule(statement=statement, nat_to=nat_to)
                    with self.assertRaises(SystemExit):
                        foomuuri.verify_rule_sanity(rule, 'f:6: ')
                    fail_mock.assert_called_once_with(
                        f'f:6: "{statement}" without address is not valid'
                    )

    def test_ct_status_valid_values(self):
        """All supported ct_status keywords pass sanity checks."""
        for status in (
            'assured',
            'confirmed',
            'dnat',
            'dying',
            'expected',
            'seen-reply',
            'snat',
        ):
            with self.subTest(status=status):
                rule = foomuuri.Rule(ct_status=status)
                foomuuri.verify_rule_sanity(rule, 'f:1: ')

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_ct_status_invalid_values_fail(self, fail_mock):
        """Unknown ct_status values trigger fail()."""
        for status in ('new', 'established', 'invalid', 'assured dying'):
            with self.subTest(status=status):
                fail_mock.reset_mock()
                rule = foomuuri.Rule(ct_status=status)
                with self.assertRaises(SystemExit):
                    foomuuri.verify_rule_sanity(rule, 'f:7: ')
                fail_mock.assert_called_once_with(
                    f'f:7: Invalid "ct_status" value: {status}'
                )
