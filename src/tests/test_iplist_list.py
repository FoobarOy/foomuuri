"""Test iplist list filtering."""
# pylint: disable=import-error,invalid-name
# ruff: file-ignore[non-lowercase-parameter-name]

import copy
import unittest
from unittest import mock

import foomuuri
from foomuuri import INTERNAL as BASE_INTERNAL


@mock.patch(
    'foomuuri.INTERNAL', new_callable=lambda: copy.deepcopy(BASE_INTERNAL)
)
class TestIPListElementContains(unittest.TestCase):
    """Test iplist list filtering by IP address."""

    def test_address_network_match(self, *_):
        """Test address, containing network and host bits."""
        self.assertTrue(
            foomuuri.iplist_element_contains(
                '10.0.0.0/24', foomuuri.ipaddress.ip_network('10.0.0.1')
            )
        )
        self.assertTrue(
            foomuuri.iplist_element_contains(
                '10.0.0.0/24',
                foomuuri.ipaddress.ip_network('10.0.0.99/24', strict=False),
            )
        )
        self.assertFalse(
            foomuuri.iplist_element_contains(
                '10.0.0.1/32', foomuuri.ipaddress.ip_network('10.0.0.0/31')
            )
        )

    def test_range(self, *_):
        """Test range (interval) elements."""
        self.assertTrue(
            foomuuri.iplist_element_contains(
                '10.0.0.10-10.0.0.20',
                foomuuri.ipaddress.ip_network('10.0.0.15'),
            )
        )
        self.assertFalse(
            foomuuri.iplist_element_contains(
                '10.0.0.10-10.0.0.20',
                foomuuri.ipaddress.ip_network('10.0.0.20/31'),
            )
        )

    def test_ip_versions_mismatch(self, *_):
        """Test IPv4/IPv6 mismatch."""
        self.assertFalse(
            foomuuri.iplist_element_contains(
                '10.0.0.0/24', foomuuri.ipaddress.ip_network('2001:db8::1')
            )
        )


class TestIterateSetElements(unittest.TestCase):
    """Test iterate_set_elements() on realistic nft --json structures."""

    def test_parses_plain_prefix_range_and_timed_elements(self):
        """Yield (addr, expire) for plain, prefix, range, and elem objects."""
        data = {
            'nftables': [
                {'metainfo': {'version': '1.1.0'}},
                {
                    'set': {
                        'name': 'foo_4',
                        'elem': [
                            '10.0.0.1',
                            {'prefix': {'addr': '10.0.1.0', 'len': 24}},
                            {'range': ['10.0.2.10', '10.0.2.20']},
                            {
                                'elem': {
                                    'val': {
                                        'prefix': {
                                            'addr': '10.0.3.0',
                                            'len': 24,
                                        }
                                    },
                                    'expires': 3661,
                                }
                            },
                            {'elem': {'val': '10.0.0.2'}},
                        ],
                    }
                },
            ]
        }
        self.assertEqual(
            list(foomuuri.iterate_set_elements(data)),
            [
                ('10.0.0.1', None),
                ('10.0.1.0/24', None),
                ('10.0.2.10-10.0.2.20', None),
                ('10.0.3.0/24', 3661),
                ('10.0.0.2', None),
            ],
        )

    def test_empty_or_none_yields_nothing(self):
        """None or empty nftables structures yield no elements."""
        for data in (None, {}, {'nftables': []}, {'nftables': [{'set': {}}]}):
            with self.subTest(data=data):
                self.assertEqual(list(foomuuri.iterate_set_elements(data)), [])


@mock.patch(
    'foomuuri.INTERNAL', new_callable=lambda: copy.deepcopy(BASE_INTERNAL)
)
class TestCommandIPListList(unittest.TestCase):
    """Test command_iplist_list() filtering and rc."""

    @staticmethod
    def run_command(INTERNAL, parameters, elements, table_mock=None):
        """Run command with mocked configuration and nft output."""
        INTERNAL.parameters = parameters
        data = {'nftables': [{'set': {'elem': elements}}]}
        print_mock = table_mock if table_mock is not None else mock.MagicMock()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_iplist', return_value={'@foo': {}}
            ),
            mock.patch('foomuuri.nft_json', side_effect=[data, {}]),
            mock.patch('foomuuri.print_table', print_mock),
        ):
            return foomuuri.command_iplist_list()

    def test_matching_needle_returns_success(self, INTERNAL):
        """Return 0 when needle matches a realistic nft prefix/range elem."""
        table_mock = mock.MagicMock()
        elements = [
            {
                'elem': {
                    'val': {'prefix': {'addr': '10.0.0.0', 'len': 24}},
                    'expires': 65,
                }
            },
            {'range': ['192.0.2.10', '192.0.2.20']},
        ]
        self.assertEqual(
            self.run_command(
                INTERNAL,
                ['list', '@foo', '10.0.0.99/24'],
                elements,
                table_mock=table_mock,
            ),
            0,
        )
        table_mock.assert_called_once_with(
            data=[
                ('Iplist', 'IPAddress', 'Timeout'),
                ('@foo', '10.0.0.0/24', '1m05s'),
            ],
            align='<<>',
            header=True,
        )

    def test_nonmatching_needle_returns_error(self, INTERNAL):
        """Return 1 when no element contains any needle."""
        self.assertEqual(
            self.run_command(
                INTERNAL,
                ['list', '@foo', '192.0.2.1'],
                [{'prefix': {'addr': '10.0.0.0', 'len': 24}}],
            ),
            1,
        )

    def test_no_needle_returns_success(self, INTERNAL):
        """Return zero for ordinary unfiltered listing."""
        self.assertEqual(
            self.run_command(INTERNAL, ['list', '@foo'], ['10.0.0.1']), 0
        )

    def test_unsupported_filter_fails(self, INTERNAL):
        """Test unsupported IP filtering fails with exact error message."""
        filters = (
            '10.0.0.1-10.0.0.2',
            '-10.0.0.1',
            '[2001:db8::1]',
        )
        for value in filters:
            with self.subTest(value=value):
                with (
                    mock.patch(
                        'foomuuri.fail', side_effect=SystemExit
                    ) as fail,
                    self.assertRaises(SystemExit),
                ):
                    self.run_command(INTERNAL, ['list', '@foo', value], [])
                fail.assert_called_once_with(
                    'Filtering by IP range, negative or bracketed value '
                    f'is not supported: {value}'
                )

    def test_unknown_suffixed_iplist_warns_and_returns_error(self, INTERNAL):
        """Unknown @foo_4 / @foo_6 warns and returns 1."""
        for name in ('@missing_4', '@missing_6'):
            with self.subTest(name=name):
                INTERNAL.parameters = ['list', name]
                with (
                    mock.patch('foomuuri.minimal_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_iplist', return_value={}
                    ),
                    mock.patch('foomuuri.nft_json', return_value=None),
                    mock.patch('foomuuri.warning') as mock_warn,
                    mock.patch('foomuuri.print_table') as mock_table,
                ):
                    rc = foomuuri.command_iplist_list()
                self.assertEqual(rc, 1)
                mock_warn.assert_called_once_with(f'Unknown iplist: {name}')
                mock_table.assert_called_once_with(
                    data=[('Iplist', 'IPAddress', 'Timeout')],
                    align='<<>',
                    header=True,
                )

    def test_existing_suffixed_iplist_succeeds(self, INTERNAL):
        """Existing @foo_4 succeeds without warning."""
        INTERNAL.parameters = ['list', '@foo_4']
        data = {'nftables': [{'set': {'elem': ['10.0.0.1']}}]}
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value={}),
            mock.patch('foomuuri.nft_json', return_value=data),
            mock.patch('foomuuri.warning') as mock_warn,
            mock.patch('foomuuri.print_table') as mock_table,
        ):
            rc = foomuuri.command_iplist_list()
        self.assertEqual(rc, 0)
        mock_warn.assert_not_called()
        mock_table.assert_called_once_with(
            data=[
                ('Iplist', 'IPAddress', 'Timeout'),
                ('@foo_4', '10.0.0.1', '-'),
            ],
            align='<<>',
            header=True,
        )

    def test_configured_iplist_ending_in_4_or_6_queries_both_families(
        self, INTERNAL
    ):
        """Configured @site_4 queries site_4_4 and site_4_6, not site_4."""
        INTERNAL.parameters = ['list']
        data4 = {'nftables': [{'set': {'elem': ['10.0.0.1']}}]}
        data6 = {'nftables': [{'set': {'elem': ['2001:db8::1']}}]}
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_iplist', return_value={'@site_4': {}}
            ),
            mock.patch(
                'foomuuri.nft_json', side_effect=[data4, data6]
            ) as mock_nft,
            mock.patch('foomuuri.warning') as mock_warn,
            mock.patch('foomuuri.print_table') as mock_table,
        ):
            rc = foomuuri.command_iplist_list()
        self.assertEqual(rc, 0)
        mock_warn.assert_not_called()
        self.assertEqual(
            mock_nft.call_args_list,
            [
                mock.call('list set inet foomuuri site_4_4'),
                mock.call('list set inet foomuuri site_4_6'),
            ],
        )
        mock_table.assert_called_once_with(
            data=[
                ('Iplist', 'IPAddress', 'Timeout'),
                ('@site_4', '10.0.0.1', '-'),
                ('@site_4', '2001:db8::1', '-'),
            ],
            align='<<>',
            header=True,
        )

    def test_invalid_iplist_name_rejected_without_calling_nft(self, INTERNAL):
        """Invalid or injected iplist names warn and never invoke nft."""
        for bad in (
            'foo; flush ruleset',
            '@foo_4\nflush ruleset',
            '@@foo',
            '@',
        ):
            with self.subTest(bad=bad):
                INTERNAL.parameters = ['list', bad]
                with (
                    mock.patch('foomuuri.minimal_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_iplist', return_value={}
                    ),
                    mock.patch('foomuuri.nft_json') as mock_nft,
                    mock.patch('foomuuri.warning') as mock_warn,
                    mock.patch('foomuuri.print_table'),
                ):
                    rc = foomuuri.command_iplist_list()
                self.assertEqual(rc, 1)
                mock_nft.assert_not_called()
                mock_warn.assert_called_once_with(
                    f'Invalid iplist name: @{bad.removeprefix("@")}'
                )


@mock.patch(
    'foomuuri.INTERNAL', new_callable=lambda: copy.deepcopy(BASE_INTERNAL)
)
class TestCommandIPListStatus(unittest.TestCase):
    """Test command_iplist_status()."""

    def test_unknown_suffixed_iplist_warns_and_returns_error(self, INTERNAL):
        """Unknown @foo_4 / @foo_6 warns and returns 1."""
        for name in ('@missing_4', '@missing_6'):
            with self.subTest(name=name):
                INTERNAL.parameters = ['status', name]
                with (
                    mock.patch('foomuuri.minimal_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_iplist', return_value={}
                    ),
                    mock.patch('foomuuri.nft_json', return_value=None),
                    mock.patch('foomuuri.warning') as mock_warn,
                    mock.patch('foomuuri.print_table') as mock_table,
                ):
                    rc = foomuuri.command_iplist_status()
                self.assertEqual(rc, 1)
                mock_warn.assert_called_once_with(f'Unknown iplist: {name}')
                mock_table.assert_called_once_with(
                    data=[('Iplist', 'Entries')],
                    align='<>',
                    header=True,
                )

    def test_existing_suffixed_iplist_succeeds(self, INTERNAL):
        """Existing @foo_4 reports entry count and returns 0."""
        INTERNAL.parameters = ['status', '@foo_4']
        data = {'nftables': [{'set': {'elem': ['10.0.0.1', '10.0.0.2']}}]}
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value={}),
            mock.patch('foomuuri.nft_json', return_value=data),
            mock.patch('foomuuri.warning') as mock_warn,
            mock.patch('foomuuri.print_table') as mock_table,
        ):
            rc = foomuuri.command_iplist_status()
        self.assertEqual(rc, 0)
        mock_warn.assert_not_called()
        mock_table.assert_called_once_with(
            data=[('Iplist', 'Entries'), ('@foo_4', '2')],
            align='<>',
            header=True,
        )

    def test_invalid_iplist_name_rejected_without_calling_nft(self, INTERNAL):
        """Invalid or injected iplist names warn and never invoke nft."""
        for bad in (
            'foo; flush ruleset',
            '@foo_4\nflush ruleset',
            '@@foo',
            '@',
        ):
            with self.subTest(bad=bad):
                INTERNAL.parameters = ['status', bad]
                with (
                    mock.patch('foomuuri.minimal_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_iplist', return_value={}
                    ),
                    mock.patch('foomuuri.nft_json') as mock_nft,
                    mock.patch('foomuuri.warning') as mock_warn,
                    mock.patch('foomuuri.print_table'),
                ):
                    rc = foomuuri.command_iplist_status()
                self.assertEqual(rc, 1)
                mock_nft.assert_not_called()
                mock_warn.assert_called_once_with(
                    f'Invalid iplist name: @{bad.removeprefix("@")}'
                )
