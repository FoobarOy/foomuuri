"""Unit tests for macro and template expansion."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


class _IsolatedMacroTestCase(unittest.TestCase):
    """Base test case isolating global CONFIG and INTERNAL state."""

    def setUp(self):
        """Patch CONFIG and INTERNAL with fresh copies."""
        self.config = copy.deepcopy(foomuuri.CONFIG)
        self.internal = copy.deepcopy(foomuuri.INTERNAL)
        self.internal.command = 'start'
        for target, replacement in (
            ('foomuuri.CONFIG', self.config),
            ('foomuuri.INTERNAL', self.internal),
        ):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)


class TestMacroIsdigit(unittest.TestCase):
    """Test macro_isdigit() helper."""

    def test_valid_and_invalid_inputs(self):
        """Accept exactly one separator followed by digits only."""
        cases = (
            ('mynet/24', '/', True),
            ('myhost:443', ':', True),
            ('[myv6]:443', ']:', True),
            ('mynet/abc', '/', False),
            ('mynet/', '/', False),
            ('/24', '/', False),
            (':443', ':', False),
            (']:443', ']:', False),
            ('mynet/²', '/', False),
            ('mynet/24/32', '/', False),
            ('mynet', '/', False),
            ('myhost:443:80', ':', False),
        )
        for word, sep, expected in cases:
            with self.subTest(word=word, sep=sep):
                self.assertEqual(foomuuri.macro_isdigit(word, sep), expected)


class TestParseConfigMacros(_IsolatedMacroTestCase):
    """Test parse_config_macros() and parse_config_templates()."""

    def test_basic_and_append(self):
        """Parse basic definitions and '+' append onto existing/new macros."""
        config = {
            'macro': [
                ('f:1: ', ['web', 'tcp', '80']),
                ('f:2: ', ['web', '+', ';', 'tcp', '443']),
                ('f:3: ', ['new_append', '+', 'udp', '53']),
            ],
        }
        macros = foomuuri.parse_config_macros(config)
        self.assertNotIn('macro', config)
        self.assertEqual(macros['web'], ['tcp', '80', ';', 'tcp', '443'])
        self.assertEqual(macros['new_append'], ['udp', '53'])

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_empty_macro_value_fails(self, fail_mock):
        """Macro without a value triggers fail()."""
        config = {'macro': [('f:1: ', ['empty_macro'])]}
        with self.assertRaises(SystemExit):
            foomuuri.parse_config_macros(config)
        fail_mock.assert_called_once_with(
            'f:1: Macro "empty_macro" does not have value'
        )

    @mock.patch('foomuuri.warning')
    def test_overwrite_warns_only_in_check_command(self, warn_mock):
        """Overwriting a macro warns during 'check' but not during 'start'."""
        for command, should_warn in (('start', False), ('check', True)):
            with self.subTest(command=command):
                warn_mock.reset_mock()
                self.internal.command = command
                config = {
                    'macro': [
                        ('f:1: ', ['ssh', 'tcp', '22']),
                        ('f:2: ', ['ssh', 'tcp', '2222']),
                    ],
                }
                macros = foomuuri.parse_config_macros(config)
                self.assertEqual(macros['ssh'], ['tcp', '2222'])
                if should_warn:
                    warn_mock.assert_called_once_with(
                        'f:2: Overwriting macro "ssh" with value "tcp 2222"'
                    )
                else:
                    warn_mock.assert_not_called()

    def test_nested_and_multipart_cartesian_expansion(self):
        """Nested macros with ';' copy prefix/suffix to every expanded part."""
        config = {
            'macro': [
                ('f:1: ', ['https', 'tcp', '443', ';', 'udp', '443']),
                ('f:2: ', ['hosts', 'saddr', '10.0.0.1', ';', 'saddr', '::1']),
                ('f:3: ', ['https_from_hosts', 'https', 'hosts']),
            ],
        }
        macros = foomuuri.parse_config_macros(config)
        self.assertEqual(
            macros['https_from_hosts'],
            [
                'tcp',
                '443',
                'saddr',
                '10.0.0.1',
                ';',
                'tcp',
                '443',
                'saddr',
                '::1',
                ';',
                'udp',
                '443',
                'saddr',
                '10.0.0.1',
                ';',
                'udp',
                '443',
                'saddr',
                '::1',
            ],
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_direct_and_indirect_macro_cycles_fail(self, fail_mock):
        """Direct and indirect self-referential macros fail cleanly."""
        cases = (
            (
                'direct',
                [('f:1: ', ['loop', 'loop'])],
            ),
            (
                'direct_multipart',
                [('f:1: ', ['loop', 'tcp', '22', ';', 'loop'])],
            ),
            (
                'indirect_two',
                [('f:1: ', ['a', 'b']), ('f:2: ', ['b', 'a'])],
            ),
            (
                'indirect_three',
                [
                    ('f:1: ', ['a', 'b']),
                    ('f:2: ', ['b', 'c']),
                    ('f:3: ', ['c', 'a']),
                ],
            ),
        )
        for name, macro_lines in cases:
            with self.subTest(case=name):
                fail_mock.reset_mock()
                with self.assertRaises(SystemExit):
                    foomuuri.parse_config_macros({'macro': list(macro_lines)})
                fail_mock.assert_called_once()
                self.assertIn('expands to itself:', fail_mock.call_args[0][0])

    def test_template_converted_to_internal_macro(self):
        """Multi-line template section becomes ';'-delimited internal macro."""
        config = {
            '_section_line': {'template web': 'f:1: '},
            'template web': [
                ('f:2: ', ['tcp', '80']),
                ('f:3: ', ['tcp', '443']),
            ],
        }
        macros = foomuuri.parse_config_macros(config)
        self.assertNotIn('template web', config)
        self.assertEqual(
            macros['_template_web'], ['tcp', '80', ';', 'tcp', '443']
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_empty_template_fails(self, fail_mock):
        """Empty template section triggers fail()."""
        config = {
            '_section_line': {'template empty': 'f:5: '},
            'template empty': [],
        }
        with self.assertRaises(SystemExit):
            foomuuri.parse_config_macros(config)
        fail_mock.assert_called_once_with('f:5: Template "empty" is empty')


class TestExpandMacros(_IsolatedMacroTestCase):
    """Test expand_macros() and expand_single_line()."""

    def test_multipart_expansion_in_rule_section(self):
        """Multi-part macros expand into multiple rules keeping context."""
        config = {
            'macro': [
                ('f:1: ', ['https', 'tcp', '443', ';', 'udp', '443']),
                ('f:2: ', ['nets', '10.0.0.1', ';', '10.0.0.2']),
            ],
            'lan-wan': [
                ('f:10: ', ['https', 'saddr', '10.0.0.1']),
                ('f:11: ', ['https', 'saddr', 'nets']),
            ],
        }
        foomuuri.expand_macros(config)
        self.assertNotIn('macro', config)
        self.assertEqual(
            config['lan-wan'],
            [
                ('f:10: ', ['tcp', '443', 'saddr', '10.0.0.1']),
                ('f:10: ', ['udp', '443', 'saddr', '10.0.0.1']),
                ('f:11: ', ['tcp', '443', 'saddr', '10.0.0.1']),
                ('f:11: ', ['tcp', '443', 'saddr', '10.0.0.2']),
                ('f:11: ', ['udp', '443', 'saddr', '10.0.0.1']),
                ('f:11: ', ['udp', '443', 'saddr', '10.0.0.2']),
            ],
        )

    def test_prefix_suffix_and_non_expanding_forms(self):
        """Handle -macro, /mask, :port, [v6]:port, quotes and invalid forms."""
        config = {
            'macro': [
                ('f:1: ', ['myip', '10.0.0.1']),
                ('f:2: ', ['mynet', '10.0.0.0']),
                ('f:3: ', ['myv6', '2001:db8::1']),
                ('f:4: ', ['myips', '10.0.0.1', ';', '10.0.0.2']),
            ],
            'lan-wan': [
                ('f:10: ', ['saddr', '-myip']),
                ('f:11: ', ['saddr', 'mynet/24']),
                ('f:12: ', ['saddr', '-mynet/24']),
                ('f:13: ', ['dnat', 'to', '[myv6]:443']),
                ('f:14: ', ['dnat', 'to', 'myip:8443']),
                ('f:15: ', ['saddr', '-myips']),
                ('f:16: ', ['saddr', 'myip/abc', 'myip:abc', '-']),
                ('f:17: ', ['comment', '"myip"', "'myip'"]),
                ('f:18: ', ['saddr', '/24', '-/24', ':443', '[]:443', '']),
            ],
        }
        foomuuri.expand_macros(config)
        self.assertEqual(
            config['lan-wan'],
            [
                ('f:10: ', ['saddr', '-10.0.0.1']),
                ('f:11: ', ['saddr', '10.0.0.0/24']),
                ('f:12: ', ['saddr', '-10.0.0.0/24']),
                ('f:13: ', ['dnat', 'to', '[2001:db8::1]:443']),
                ('f:14: ', ['dnat', 'to', '10.0.0.1:8443']),
                ('f:15: ', ['saddr', '-10.0.0.1']),
                ('f:15: ', ['saddr', '-10.0.0.2']),
                ('f:16: ', ['saddr', 'myip/abc', 'myip:abc', '-']),
                ('f:17: ', ['comment', '"myip"', "'myip'"]),
                ('f:18: ', ['saddr', '/24', '-/24', ':443', '[]:443', '']),
            ],
        )

    def test_template_expansion_and_trailing_keyword(self):
        """Expand 'template name' with prefix/suffix; ignore bare trailing."""
        config = {
            '_section_line': {'template web': 'f:1: '},
            'macro': [('f:2: ', ['http', 'tcp', '80'])],
            'template web': [
                ('f:3: ', ['http']),
                ('f:4: ', ['tcp', '443']),
            ],
            'lan-wan': [
                ('f:10: ', ['saddr', '10.0.0.1', 'template', 'web', 'log']),
                ('f:11: ', ['comment', 'template']),
            ],
        }
        foomuuri.expand_macros(config)
        self.assertEqual(
            config['lan-wan'],
            [
                ('f:10: ', ['saddr', '10.0.0.1', 'tcp', '80', 'log']),
                ('f:10: ', ['saddr', '10.0.0.1', 'tcp', '443', 'log']),
                ('f:11: ', ['comment', 'template']),
            ],
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_unknown_template_fails(self, fail_mock):
        """Referencing an undefined template calls fail()."""
        config = {
            'lan-wan': [('f:10: ', ['template', 'nonexistent'])],
        }
        with self.assertRaises(SystemExit):
            foomuuri.expand_macros(config)
        fail_mock.assert_called_once_with(
            'f:10: Unknown template name: nonexistent'
        )

    @mock.patch('foomuuri.warning')
    def test_foomuuri_and_zone_sections_not_expanded(self, warn_mock):
        """Macros in foomuuri{} and zone{} are not expanded and warn."""
        config = {
            'macro': [('f:1: ', ['ssh', 'tcp', '22'])],
            'foomuuri': [('f:2: ', ['log_prefix', 'ssh'])],
            'zone': [('f:3: ', ['ssh', 'eth0'])],
            '_section_line': {'zone': 'f:3: '},
        }
        foomuuri.expand_macros(config)
        self.assertEqual(
            config['foomuuri'], [('f:2: ', ['log_prefix', 'ssh'])]
        )
        self.assertEqual(config['zone'], [('f:3: ', ['ssh', 'eth0'])])
        self.assertEqual(config['_section_line'], {'zone': 'f:3: '})
        self.assertEqual(
            warn_mock.call_args_list,
            [
                mock.call(
                    'f:2: Macro "ssh" is not expanded in "foomuuri" section: '
                    'log_prefix ssh'
                ),
                mock.call(
                    'f:3: Macro "ssh" is not expanded in "zone" section: '
                    'ssh eth0'
                ),
            ],
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_template_loop_hits_recursion_limit(self, fail_mock):
        """Cyclic templates abort when CONFIG.recursion_limit is exceeded."""
        self.config.recursion_limit = 5
        config = {
            '_section_line': {
                'template a': 'f:1: ',
                'template b': 'f:2: ',
            },
            'template a': [('f:1: ', ['template', 'b'])],
            'template b': [('f:2: ', ['template', 'a'])],
            'any-any': [('f:10: ', ['template', 'a'])],
        }
        with self.assertRaises(SystemExit):
            foomuuri.expand_macros(config)
        fail_mock.assert_called_once()
        self.assertIn(
            'f:10: Possible macro or template loop in "any-any":',
            fail_mock.call_args[0][0],
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_recursion_limit_for_fanout_expansion(self, fail_mock):
        """Fan-out exceeding CONFIG.recursion_limit triggers loop error."""
        self.config.recursion_limit = 2
        config = {
            'macro': [
                ('f:1: ', ['p', 'tcp', '80', ';', 'tcp', '443']),
                ('f:2: ', ['h', '10.0.0.1', ';', '10.0.0.2']),
            ],
            'lan-wan': [('f:10: ', ['p', 'saddr', 'h'])],
        }
        with self.assertRaises(SystemExit):
            foomuuri.expand_macros(config)
        fail_mock.assert_called_once()
        self.assertIn(
            'Possible macro or template loop in "lan-wan":',
            fail_mock.call_args[0][0],
        )
