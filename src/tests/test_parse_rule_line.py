"""Test parse_rule_line()."""
# pylint: disable=import-error

import unittest
import unittest.mock

from foomuuri import (
    Rule,
    cgroup_match,
    filter_any_zonelist,
    insert_any_zones,
    parse_rule_line,
)


class TestParseRuleLine(unittest.TestCase):
    """Test parse_rule_line()."""

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_incomplete_helper(self, fail):
        """Reject incomplete helper rule."""
        for line, error in (
            (['helper', 'ftp-21'], '"helper" without "protocol" is not valid'),
            (
                ['tcp', 'helper', 'ftp-21'],
                '"helper" without "dport" is not valid',
            ),
        ):
            with self.subTest(line=line):
                with self.assertRaises(SystemExit):
                    parse_rule_line(('File line: ', line))
                fail.assert_called_with(f'File line: {error}')

    def test_valid_helper(self):
        """Accept valid helper rule."""
        rule = parse_rule_line(
            ('File line: ', ['tcp', '21', 'helper', 'ftp-21'])
        )
        self.assertEqual(rule.protocol, 'tcp')
        self.assertEqual(rule.dport, '21')
        self.assertEqual(rule.helper, 'ftp-21')

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_duplicate_conflicting_protocol_rejected(self, fail):
        """Reject conflicting protocols regardless of protocol keyword form."""
        for line, existing in (
            (['tcp', 'protocol', 'gre'], 'tcp'),
            (['protocol', 'gre', 'tcp'], 'gre'),
            (['protocol', 'gre', 'protocol', 'esp'], 'gre'),
            (['protocol', 'gre', 'protocol', 'ah'], 'gre'),
        ):
            with self.subTest(line=line):
                with self.assertRaises(SystemExit):
                    parse_rule_line(('File line: ', line))
                fail.assert_called_with(
                    f"File line: Rule's protocol is already set to "
                    f'"{existing}": {" ".join(line)}'
                )

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_dangling_protocol_rejected(self, fail):
        """Reject trailing protocol keyword without a value."""
        for line in (['protocol'], ['tcp', 'protocol']):
            with self.subTest(line=line):
                with self.assertRaises(SystemExit):
                    parse_rule_line(('File line: ', line))
                fail.assert_called_with(
                    'File line: "protocol" without value is not valid'
                )

    def test_repeated_identical_protocol_allowed(self):
        """Allow repeating the same protocol (e.g. via macro/template)."""
        for line, expected in (
            (['tcp', 'protocol', 'tcp'], 'tcp'),
            (['protocol', 'gre', 'protocol', 'gre'], 'gre'),
            (['protocol', 'tcp', '22'], 'tcp'),
        ):
            with self.subTest(line=line):
                rule = parse_rule_line(('File line: ', line))
                self.assertEqual(rule.protocol, expected)


class TestCgroupMatch(unittest.TestCase):
    """Test cgroup_match() classification and formatting."""

    def test_numeric_and_cgroupv2_paths(self):
        """Classify numeric cgroupv1 IDs vs digit-prefixed/negated cgroupv2."""
        for value, expected in (
            ('10', 'meta cgroup 10 '),
            ('0x100001', 'meta cgroup 0x100001 '),
            ('15 16 20-30', 'meta cgroup { 15, 16, 20-30 } '),
            ('-40', 'meta cgroup != 40 '),
            ('-43 -50-60', 'meta cgroup != { 43, 50-60 } '),
            ('!= 40', 'meta cgroup != 40 '),
            ('user.slice', 'socket cgroupv2 level 1 "user.slice" '),
            (
                'system.slice/sshd.service',
                'socket cgroupv2 level 2 "system.slice/sshd.service" ',
            ),
            ('100.slice', 'socket cgroupv2 level 1 "100.slice" '),
            (
                '00-app.slice/foo.service',
                'socket cgroupv2 level 2 "00-app.slice/foo.service" ',
            ),
            ('-user.slice', 'socket cgroupv2 level 1 != "user.slice" '),
            ('-100.slice', 'socket cgroupv2 level 1 != "100.slice" '),
            ('!= user.slice', 'socket cgroupv2 level 1 != "user.slice" '),
            ('== 100.slice', 'socket cgroupv2 level 1 "100.slice" '),
        ):
            with self.subTest(value=value):
                rule = Rule(cgroup=value, fileline='f:1: ')
                self.assertEqual(cgroup_match(rule), expected)

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_invalid_cgroupv2_values_rejected(self, fail):
        """Reject multiple cgroupv2 paths, bad operators, and bare dashes."""
        for bad in (
            'user.slice system.slice',
            '10 user.slice',
            '< user.slice',
            '!= -user.slice',
            '-',
            '!=',
        ):
            with self.subTest(value=bad):
                rule = Rule(cgroup=bad, fileline='f:1: ')
                with self.assertRaises(SystemExit):
                    cgroup_match(rule)
                fail.assert_called()


class TestFilterAnyZonelist(unittest.TestCase):
    """Test filter_any_zonelist() and insert_any_zones() zone validation."""

    def test_valid_positive_and_negative_zones(self):
        """Accept known zones in both positive and negative lists."""
        zones = {'localhost': [], 'public': ['eth0'], 'lan': ['eth1']}
        rule = Rule(szone='public lan', dzone='-lan', fileline='f:1: ')
        self.assertEqual(
            filter_any_zonelist(rule, 'szone', zones),
            (True, ['public', 'lan']),
        )
        self.assertEqual(
            filter_any_zonelist(rule, 'dzone', zones),
            (False, ['lan']),
        )

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_unknown_zone_rejected(self, fail):
        """Reject unknown positive, negative, and bare-dash zone names."""
        zones = {'localhost': [], 'public': ['eth0']}
        for srcdst, value, bad in (
            ('szone', 'typo', 'typo'),
            ('szone', '-typo', 'typo'),
            ('dzone', '-', ''),
            ('dzone', 'public ghost', 'ghost'),
        ):
            with self.subTest(srcdst=srcdst, value=value):
                rule = Rule(
                    **{srcdst: value},
                    fileline='f:2: ',
                    line=['tcp', '22', srcdst, value],
                )
                with self.assertRaises(SystemExit):
                    filter_any_zonelist(rule, srcdst, zones)
                fail.assert_called_with(
                    f'f:2: Unknown zone "{bad}" in "{srcdst}": '
                    f'tcp 22 {srcdst} {value}'
                )

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_insert_any_zones_validates_dzone_even_when_szone_unmatched(
        self, fail
    ):
        """Validate both szone and dzone on every rule in any-any."""
        zones = {'localhost': []}
        rules = {
            ('any', 'any'): [
                Rule(
                    szone='localhost',
                    dzone='-ghost',
                    fileline='f:3: ',
                    line=[
                        'tcp',
                        '22',
                        'szone',
                        'localhost',
                        'dzone',
                        '-ghost',
                    ],
                )
            ]
        }
        with self.assertRaises(SystemExit):
            insert_any_zones(zones, rules)
        fail.assert_called_once_with(
            'f:3: Unknown zone "ghost" in "dzone": '
            'tcp 22 szone localhost dzone -ghost'
        )
