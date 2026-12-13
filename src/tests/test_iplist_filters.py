"""Unit tests for iplist xml/html filters and lxml_parser()."""
# pylint: disable=import-error

import unittest
from unittest import mock

import foomuuri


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
