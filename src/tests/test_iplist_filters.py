"""Unit tests for iplist filters, lxml_parser(), and iplist_parse_content()."""
# pylint: disable=import-error

import subprocess
import unittest
from unittest import mock

import foomuuri


class TestIPListShellAndJsonFilters(unittest.TestCase):
    """Test |shell:, |json:, chaining, and missing-lxml paths."""

    def test_no_filter_and_empty_content(self):
        """Return content unchanged without filter, and '' on empty input."""
        self.assertEqual(
            foomuuri.iplist_apply_filters('src', '10.0.0.1\n'), '10.0.0.1\n'
        )
        self.assertEqual(
            foomuuri.iplist_apply_filters('src|json:.ips[]', ''), ''
        )

    def test_json_filter_invokes_jq(self):
        """|json: filter calls run_program_pipe with jq --raw-output."""
        with mock.patch(
            'foomuuri.run_program_pipe', return_value='10.0.0.1\n10.0.0.2\n'
        ) as pipe_mock:
            result = foomuuri.iplist_apply_filters(
                'src|json:.prefixes[].ip_prefix', '{"prefixes": []}'
            )
        self.assertEqual(result, '10.0.0.1\n10.0.0.2\n')
        pipe_mock.assert_called_once_with(
            ['jq', '--raw-output', '.prefixes[].ip_prefix'],
            '{"prefixes": []}',
        )

    def test_json_filter_failure_returns_empty_string(self):
        """Return '' when run_program_pipe returns None."""
        with mock.patch('foomuuri.run_program_pipe', return_value=None):
            result = foomuuri.iplist_apply_filters('src|json:.ips[]', '{}')
        self.assertEqual(result, '')

    def test_shell_filter_splits_args_with_shlex(self):
        """|shell: filter passes shlex-split command and text to pipe."""
        with mock.patch(
            'foomuuri.run_program_pipe', return_value='10.0.0.1\n'
        ) as pipe_mock:
            result = foomuuri.iplist_apply_filters(
                "src|shell:awk '{print $1}'", '10.0.0.1 comment\n'
            )
        self.assertEqual(result, '10.0.0.1\n')
        pipe_mock.assert_called_once_with(
            ['awk', '{print $1}'], '10.0.0.1 comment\n'
        )

    @mock.patch('foomuuri.warning')
    def test_shell_filter_invalid_quotes_warns(self, warn_mock):
        """Unclosed quotes in |shell: warn and fail closed with empty text."""
        with mock.patch('foomuuri.run_program_pipe') as pipe_mock:
            result = foomuuri.iplist_apply_filters(
                'src|shell:"unclosed', '10.0.0.1\n'
            )
        self.assertEqual(result, '')
        pipe_mock.assert_not_called()
        warn_mock.assert_called_once_with(
            'Invalid iplist filter: |shell:"unclosed'
        )

    @mock.patch('foomuuri.warning')
    def test_missing_jq_or_timeout_warns_without_aborting(self, warn_mock):
        """Missing jq or timeout warns and returns '' instead of exiting."""
        for exc in (
            FileNotFoundError('No such file or directory: jq'),
            subprocess.TimeoutExpired(['jq'], 60),
        ):
            with self.subTest(exc=type(exc).__name__):
                warn_mock.reset_mock()
                with mock.patch('subprocess.run', side_effect=exc):
                    result = foomuuri.iplist_apply_filters(
                        'src|json:.ips[]', '{"ips": ["10.0.0.1"]}'
                    )
                self.assertEqual(result, '')
                warn_mock.assert_called_once()
                self.assertIn(
                    'Failed to run command "jq --raw-output \'.ips[]\'"',
                    warn_mock.call_args.args[0],
                )

    def test_chained_filters_pass_output_and_short_circuit_on_empty(self):
        """Chained filters pipe intermediate text and stop on empty text."""
        with mock.patch(
            'foomuuri.run_program_pipe',
            side_effect=['10.0.0.1\n192.0.2.1\n', '192.0.2.1\n'],
        ) as pipe_mock:
            result = foomuuri.iplist_apply_filters(
                'src|json:.ips[]|shell:grep -v ^10\\.', '{}'
            )
        self.assertEqual(result, '192.0.2.1\n')
        self.assertEqual(
            pipe_mock.call_args_list,
            [
                mock.call(['jq', '--raw-output', '.ips[]'], '{}'),
                mock.call(['grep', '-v', '^10.'], '10.0.0.1\n192.0.2.1\n'),
            ],
        )

        with mock.patch(
            'foomuuri.run_program_pipe', side_effect=['', 'should not run']
        ) as pipe_mock:
            result = foomuuri.iplist_apply_filters(
                'src|json:.ips[]|shell:cat', '{}'
            )
        self.assertEqual(result, '')
        pipe_mock.assert_called_once()

    @mock.patch('foomuuri.HAVE_LXML', False)
    @mock.patch('foomuuri.warning')
    def test_html_and_xml_warn_when_lxml_missing(self, warn_mock):
        """|html: and |xml: warn and return '' when python-lxml is missing."""
        for spec in ('html://ip/text()', 'xml://ip/text()'):
            with self.subTest(spec=spec):
                warn_mock.reset_mock()
                result = foomuuri.iplist_apply_filters(
                    f'src|{spec}', '<ip>10.0.0.1</ip>'
                )
                self.assertEqual(result, '')
                warn_mock.assert_called_once_with('No python-lxml installed')


class TestIPListParseContent(unittest.TestCase):
    """Test iplist_parse_content()."""

    @mock.patch('foomuuri.warning')
    def test_valid_ips_and_comments(self, warn_mock):
        """Parse IPv4/IPv6/CIDR tokens and ignore # and ; comments."""
        content = (
            '# Header comment\n'
            '10.0.0.1 10.0.0.0/24 ; trailing comment 999.999.999.999\n'
            '2001:db8::/32 # another comment badtoken\n'
            '; full line comment\n'
        )
        result = foomuuri.iplist_parse_content('src', content)
        self.assertEqual(result, ['10.0.0.1', '10.0.0.0/24', '2001:db8::/32'])
        warn_mock.assert_not_called()

    def test_empty_after_filter_returns_empty_list(self):
        """Return empty list when filtered content is empty."""
        with mock.patch('foomuuri.run_program_pipe', return_value=''):
            self.assertEqual(
                foomuuri.iplist_parse_content('src|json:.ips[]', '{}'), []
            )

    @mock.patch('foomuuri.warning')
    def test_invalid_entries_warn_and_suppress_after_five(self, warn_mock):
        """Warn on first five invalid tokens (64-char cap), then suppress."""
        long_bad = 'x' * 80
        content = (
            f'10.0.0.1 {long_bad} bad2 bad3 bad4 bad5 bad6 bad7 192.0.2.1\n'
        )
        result = foomuuri.iplist_parse_content('src', content)
        self.assertEqual(result, ['10.0.0.1', '192.0.2.1'])
        self.assertEqual(
            warn_mock.call_args_list,
            [
                mock.call(f'Unknown entry in iplist "src": {"x" * 64}'),
                mock.call('Unknown entry in iplist "src": bad2'),
                mock.call('Unknown entry in iplist "src": bad3'),
                mock.call('Unknown entry in iplist "src": bad4'),
                mock.call('Unknown entry in iplist "src": bad5'),
                mock.call('2 additional warnings suppressed for iplist "src"'),
            ],
        )


@unittest.skipUnless(foomuuri.HAVE_LXML, 'python-lxml not installed')
class TestIPListLxmlFilters(unittest.TestCase):
    """Test lxml_parser() via iplist_apply_filters()."""

    def test_xml_with_encoding_declaration(self):
        """XML with <?xml encoding=...?> parses without ValueError."""
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<list><ip>10.0.0.1</ip><ip>10.0.0.2</ip></list>'
        )
        result = foomuuri.iplist_apply_filters('src|xml://ip/text()', xml)
        self.assertEqual(result, '10.0.0.1\n10.0.0.2')

        xml_latin1 = (
            '<?xml version="1.0" encoding="ISO-8859-1"?>'
            '<list><note>äöå</note><ip>192.0.2.1</ip></list>'
        )
        result = foomuuri.iplist_apply_filters(
            'src|xml://ip/text()', xml_latin1
        )
        self.assertEqual(result, '192.0.2.1')

    def test_html_normal_and_empty(self):
        """HTML filter extracts text and handles empty/comment HTML safely."""
        html = '<html><body><div><pre>10.0.0.1\n10.0.0.2</pre></div></body>'
        result = foomuuri.iplist_apply_filters(
            'src|html://div/pre/text()', html
        )
        self.assertEqual(result, '10.0.0.1\n10.0.0.2')

        for empty in ('   ', '<!-- comment only -->'):
            with (
                self.subTest(empty=empty),
                mock.patch('foomuuri.warning') as mock_warn,
            ):
                result = foomuuri.iplist_apply_filters(
                    'src|html://pre/text()', empty
                )
                self.assertEqual(result, '')
                mock_warn.assert_not_called()

    def test_xpath_string_scalar(self):
        """String XPath result is returned directly, not joined by chars."""
        xml = '<list><ip>10.0.0.1</ip></list>'
        result = foomuuri.iplist_apply_filters('src|xml:string(//ip)', xml)
        self.assertEqual(result, '10.0.0.1')

    def test_xpath_non_string_results_warn_instead_of_crashing(self):
        """Element, float, and bool XPath results warn and return empty."""
        xml = '<list><ip>10.0.0.1</ip></list>'
        for xpath in ('//ip', 'count(//ip)', 'boolean(//ip)'):
            with (
                self.subTest(xpath=xpath),
                mock.patch('foomuuri.warning') as mock_warn,
            ):
                result = foomuuri.iplist_apply_filters(f'src|xml:{xpath}', xml)
                self.assertEqual(result, '')
                mock_warn.assert_called_once()
                self.assertIn(
                    'did not return strings', mock_warn.call_args.args[0]
                )

    def test_invalid_xml_and_xpath_warn(self):
        """Malformed XML and invalid XPath log warning and return empty."""
        cases = (
            ('src|xml://ip/text()', '<unclosed>'),
            ('src|xml://[', '<list/>'),
        )
        for source, content in cases:
            with (
                self.subTest(source=source),
                mock.patch('foomuuri.warning') as mock_warn,
            ):
                result = foomuuri.iplist_apply_filters(source, content)
                self.assertEqual(result, '')
                mock_warn.assert_called_once()
                self.assertIn(
                    'Failed to parse iplist xml/html',
                    mock_warn.call_args.args[0],
                )

    def test_xml_external_entities_not_resolved(self):
        """External entities are not expanded by XMLParser."""
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>'
            '<r><ip>&xxe;</ip></r>'
        )
        result = foomuuri.iplist_apply_filters('src|xml://ip/text()', xml)
        self.assertEqual(result, '')
