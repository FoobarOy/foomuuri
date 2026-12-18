"""Test parse_rule_line()."""
# pylint: disable=import-error

import unittest
import unittest.mock

from foomuuri import parse_rule_line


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
