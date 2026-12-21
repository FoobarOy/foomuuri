"""Unit tests for iplist CLI commands, manual cache ops, and helpers."""
# pylint: disable=import-error

import copy
import socket
import time
import unittest
from unittest import mock

import foomuuri


class TestIPListHelpers(unittest.TestCase):
    """Test iplist_verify_filters(), resolve_one_hostname(), active_sets()."""

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_verify_filters_accepts_valid_and_reports_invalid(self, fail_mock):
        """Accept known filters and fail on unknown or argumentless filters."""
        valid = [
            'https://example.com/a|missing-ok',
            'https://example.com/b|shell:cat|json:.ips[]',
            'https://example.com/c|html://pre/text()|xml://ip/text()',
        ]
        foomuuri.iplist_verify_filters('@good', valid, 'f:1: ')
        fail_mock.assert_not_called()

        for source, expected in (
            (
                'https://example.com/x|unknown:1',
                (
                    'f:2: Unknown filter "|unknown:1" in iplist '
                    '"@bad https://example.com/x|unknown:1"'
                ),
            ),
            (
                'https://example.com/y|json:',
                (
                    'f:2: Filter "|json:" requires arguments in iplist '
                    '"@bad https://example.com/y|json:"'
                ),
            ),
        ):
            with self.subTest(source=source):
                fail_mock.reset_mock()
                with self.assertRaises(SystemExit):
                    foomuuri.iplist_verify_filters('@bad', [source], 'f:2: ')
                fail_mock.assert_called_once_with(expected)

    @mock.patch('foomuuri.warning')
    def test_resolve_one_hostname_success_warning_and_gaierror(
        self, warn_mock
    ):
        """Resolve hostname, warn on filter colon, and return None on error."""
        fake_info = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.1', 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('2001:db8::1', 0)),
        ]
        with mock.patch(
            'socket.getaddrinfo', return_value=fake_info
        ) as addr_mock:
            result = foomuuri.resolve_one_hostname('host.example|missing-ok')
        self.assertEqual(result, {'192.0.2.1', '2001:db8::1'})
        addr_mock.assert_called_once_with('host.example', None)
        warn_mock.assert_not_called()

        with mock.patch('socket.getaddrinfo', side_effect=socket.gaierror):
            result = foomuuri.resolve_one_hostname('bad.example|json:.ip')
        self.assertIsNone(result)
        warn_mock.assert_called_once_with(
            'Iplist filters are not supported for hostnames: '
            'bad.example|json:.ip'
        )

    def test_active_sets_extracts_names_and_handles_empty(self):
        """Extract @name prefixes from nft list sets JSON or empty set."""
        with mock.patch('foomuuri.nft_json', return_value=None):
            self.assertEqual(foomuuri.active_sets(), set())

        nft_data = {
            'nftables': [
                {'metainfo': {'version': '1.1.0'}},
                {'set': {'name': 'foo_4'}},
                {'set': {'name': 'foo_6'}},
                {'set': {'name': 'bar_4'}},
            ]
        }
        with mock.patch('foomuuri.nft_json', return_value=nft_data):
            self.assertEqual(foomuuri.active_sets(), {'@foo', '@bar'})


class TestIPListManualCache(unittest.TestCase):
    """Test IPListSourceCache manual operations."""

    def test_add_delete_and_flush_manual(self):
        """Add with default/inline/never timeouts, delete, and flush."""
        cache = foomuuri.IPListSourceCache()
        before = int(time.time())
        cache.add_manual(
            '@ban',
            ['10.0.0.1', '2h', '2001:db8::1', '1000d', '10.0.0.2'],
            timeout=600,
        )
        after = int(time.time())

        entry = cache['manual.@ban']
        self.assertTrue(entry['dirty'])
        self.assertGreaterEqual(entry['ip']['10.0.0.1'], before + 600)
        self.assertLessEqual(entry['ip']['10.0.0.1'], after + 600)
        self.assertGreaterEqual(entry['ip']['2001:db8::1'], before + 7200)
        self.assertLessEqual(entry['ip']['2001:db8::1'], after + 7200)
        self.assertEqual(
            entry['ip']['10.0.0.2'], foomuuri.IPListSourceCache.expire_never
        )

        entry['dirty'] = False
        cache.delete_manual('@ban', ['10.0.0.1', '192.0.2.99'])
        self.assertTrue(entry['dirty'])
        self.assertNotIn('10.0.0.1', entry['ip'])
        self.assertIn('2001:db8::1', entry['ip'])

        entry['dirty'] = False
        cache.flush_manual('@ban')
        self.assertTrue(entry['dirty'])
        self.assertEqual(entry['ip'], {})

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_add_manual_rejects_invalid_token(self, fail_mock):
        """Reject non-IP, non-duration tokens in add_manual()."""
        cache = foomuuri.IPListSourceCache()
        with self.assertRaises(SystemExit):
            cache.add_manual('@ban', ['not-an-ip'], timeout=60)
        fail_mock.assert_called_once_with('Invalid IP address not-an-ip')


class TestIPListOutputFormatting(unittest.TestCase):
    """Test iplist_output_add_element() and iplist_output_values()."""

    def test_output_add_element_refresh_and_start_modes(self):
        """Split IPv4/IPv6, emit flush on refresh, and format timeouts."""
        now = 1_800_000_000
        val = foomuuri.IPListValue(
            name='@mix',
            addresses={
                '10.0.0.1': now + 60,
                '10.0.0.2': now - 5,  # expired -> clamped to 1s
                '2001:db8::1': foomuuri.IPListSourceCache.expire_never,
            },
        )

        out_refresh = []
        with mock.patch('foomuuri.OUT', out_refresh):
            foomuuri.iplist_output_add_element(val, flush=True, now=now)
        self.assertEqual(
            out_refresh,
            [
                'flush set inet foomuuri mix_4',
                'add element inet foomuuri mix_4 {',
                '10.0.0.1 timeout 60s,',
                '10.0.0.2 timeout 1s,',
                '}',
                'flush set inet foomuuri mix_6',
                'add element inet foomuuri mix_6 {',
                '2001:db8::1,',
                '}',
            ],
        )

        out_start = []
        with mock.patch('foomuuri.OUT', out_start):
            foomuuri.iplist_output_add_element(val, flush=False, now=now)
        self.assertNotIn('flush set inet foomuuri mix_4', out_start)
        self.assertNotIn('flush set inet foomuuri mix_6', out_start)
        self.assertIn('10.0.0.1 timeout 60s,', out_start)
        self.assertIn('2001:db8::1,', out_start)

    @mock.patch('foomuuri.warning')
    def test_output_values_warns_inactive_and_filters_update_only(
        self, warn_mock
    ):
        """Skip unlisted iplists and warn when active set is missing."""
        iplists = foomuuri.IPLists(
            {
                '@active': foomuuri.IPList(),
                '@inactive': foomuuri.IPList(),
                '@skipped': foomuuri.IPList(),
            }
        )
        cache = foomuuri.IPListSourceCache()
        out_buf = []
        internal = copy.deepcopy(foomuuri.INTERNAL)
        internal.force = 0
        with (
            mock.patch('foomuuri.INTERNAL', internal),
            mock.patch('foomuuri.OUT', out_buf),
            mock.patch('foomuuri.verbose'),
        ):
            err = foomuuri.iplist_output_values(
                iplists,
                cache,
                currently_active={'@active', '@skipped'},
                update_only={'@active', '@inactive'},
                cmd_is_refresh=True,
            )

        self.assertEqual(err, 0)
        warn_mock.assert_called_once_with(
            'Iplist "@inactive" does not exist in currently active firewall'
        )
        self.assertIn('flush set inet foomuuri active_4', out_buf)
        self.assertNotIn('flush set inet foomuuri skipped_4', out_buf)


class TestIPListCommands(unittest.TestCase):
    """Test command_iplist_add(), del(), flush(), and refresh()."""

    def setUp(self):
        """Isolate CONFIG and INTERNAL for iplist command tests."""
        self.cfg = copy.deepcopy(foomuuri.CONFIG)
        self.state = copy.deepcopy(foomuuri.INTERNAL)
        self.state.root_power = True
        self.state.parameters = []
        self.enterContext(mock.patch('foomuuri.CONFIG', self.cfg))
        self.enterContext(mock.patch('foomuuri.INTERNAL', self.state))

    @staticmethod
    def _sample_iplists() -> foomuuri.IPLists:
        """Build two sample iplists with distinct timeout options."""
        opts_a = foomuuri.IPListOptions(
            element_timeout=120, url_timeout=300, dns_timeout=600
        )
        opts_b = foomuuri.IPListOptions(
            element_timeout=0, url_timeout=300, dns_timeout=900
        )
        return foomuuri.IPLists(
            {
                '@a': foomuuri.IPList(options=opts_a),
                '@b': foomuuri.IPList(options=opts_b),
            }
        )

    def test_command_iplist_add_timeouts_and_unknown_name(self):
        """Use element_timeout or max(url,dns) fallback; fail on unknown."""
        iplists = self._sample_iplists()
        for name, expected_timeout in (('a', 120), ('@b', 900)):
            with self.subTest(name=name):
                self.state.parameters = ['add', name, '10.0.0.1']
                cache = mock.MagicMock()
                with (
                    mock.patch('foomuuri.minimal_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_iplist', return_value=iplists
                    ),
                    mock.patch(
                        'foomuuri.IPListSourceCache.read', return_value=cache
                    ),
                    mock.patch(
                        'foomuuri.iplist_output_and_apply', return_value=0
                    ) as apply_mock,
                ):
                    rc = foomuuri.command_iplist_add()
                self.assertEqual(rc, 0)
                canon = f'@{name.removeprefix("@")}'
                cache.add_manual.assert_called_once_with(
                    canon, ['10.0.0.1'], expected_timeout
                )
                apply_mock.assert_called_once_with(
                    iplists, cache, {canon}, {canon}
                )

        self.state.parameters = ['add', '@missing', '10.0.0.1']
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read'),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_iplist_add()
        fail_mock.assert_called_once_with('Unknown iplist: @missing')

    def test_command_iplist_del_and_unknown_name(self):
        """Delete manual entries and apply; fail on unknown iplist."""
        iplists = self._sample_iplists()
        self.state.parameters = ['del', 'a', '10.0.0.1', '10.0.0.2']
        cache = mock.MagicMock()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read', return_value=cache),
            mock.patch(
                'foomuuri.iplist_output_and_apply', return_value=0
            ) as apply_mock,
        ):
            self.assertEqual(foomuuri.command_iplist_del(), 0)
        cache.delete_manual.assert_called_once_with(
            '@a', ['10.0.0.1', '10.0.0.2']
        )
        apply_mock.assert_called_once_with(iplists, cache, {'@a'}, {'@a'})

        # Dynamic iplist deletes active kernel entries without flushing set
        dyn_iplists = foomuuri.IPLists(
            {
                '@banned': foomuuri.IPList(
                    options=foomuuri.IPListOptions(dynamic=True),
                    sources=['10.0.0.1'],
                )
            }
        )
        self.state.parameters = [
            'del',
            '@banned',
            '203.0.113.5',
            '2001:0db8::1',
            '198.51.100.9',
        ]
        dyn_cache = foomuuri.IPListSourceCache()
        out_buf: list[str] = []
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_iplist', return_value=dyn_iplists
            ),
            mock.patch(
                'foomuuri.IPListSourceCache.read', return_value=dyn_cache
            ),
            mock.patch(
                'foomuuri.read_iplist_elements',
                return_value=(
                    '@banned',
                    [('203.0.113.5', 100), ('2001:db8::1', 100)],
                ),
            ),
            mock.patch('foomuuri.OUT', out_buf),
            mock.patch('foomuuri.verbose'),
            mock.patch('foomuuri.run_program_rc', return_value=0) as run_mock,
            mock.patch.object(dyn_cache, 'write') as write_mock,
        ):
            self.assertEqual(foomuuri.command_iplist_del(), 0)
        nft_input = run_mock.call_args.kwargs['stdin']
        self.assertNotIn('flush set', nft_input)
        self.assertIn('delete element inet foomuuri banned_4', nft_input)
        self.assertIn('203.0.113.5,', nft_input)
        self.assertIn('delete element inet foomuuri banned_6', nft_input)
        self.assertIn('2001:db8::1,', nft_input)
        self.assertNotIn('198.51.100.9', nft_input)
        self.assertIn('add element inet foomuuri banned_4', nft_input)
        self.assertIn('10.0.0.1,', nft_input)
        write_mock.assert_called_once_with(dyn_iplists)

        self.state.parameters = ['del', '@nope', '10.0.0.1']
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read'),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_iplist_del()
        fail_mock.assert_called_once_with('Unknown iplist: @nope')

    def test_command_iplist_flush_all_specific_and_unknown(self):
        """Flush all iplists by default, specific names, or fail on unknown."""
        iplists = self._sample_iplists()

        # Flush all when no names given
        self.state.parameters = ['flush']
        cache = mock.MagicMock()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read', return_value=cache),
            mock.patch(
                'foomuuri.iplist_output_and_apply', return_value=0
            ) as apply_mock,
        ):
            self.assertEqual(foomuuri.command_iplist_flush(), 0)
        self.assertEqual(
            {c.args[0] for c in cache.flush_manual.call_args_list},
            {'@a', '@b'},
        )
        apply_mock.assert_called_once_with(
            iplists, cache, {'@a', '@b'}, {'@a', '@b'}, flush_dynamic=True
        )

        # Flush specific iplist
        self.state.parameters = ['flush', 'b']
        cache = mock.MagicMock()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read', return_value=cache),
            mock.patch(
                'foomuuri.iplist_output_and_apply', return_value=0
            ) as apply_mock,
        ):
            self.assertEqual(foomuuri.command_iplist_flush(), 0)
        cache.flush_manual.assert_called_once_with('@b')
        apply_mock.assert_called_once_with(
            iplists, cache, {'@b'}, {'@b'}, flush_dynamic=True
        )

        # Unknown iplist fails
        self.state.parameters = ['flush', '@ghost']
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read'),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_iplist_flush()
        fail_mock.assert_called_once_with('Unknown iplist: @ghost')

    def test_command_iplist_refresh_filters_fallback_and_notifications(self):
        """Refresh validates args, falls back non-root, and notifies."""
        iplists = self._sample_iplists()
        self.state.parameters = ['refresh', 'a', '@unknown']
        self.state.root_power = False
        cache = mock.MagicMock()
        loc_opts = foomuuri.IPListSourceOptions()
        host_opts = foomuuri.IPListSourceOptions()

        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch('foomuuri.parse_config_iplist', return_value=iplists),
            mock.patch('foomuuri.IPListSourceCache.read', return_value=cache),
            mock.patch(
                'foomuuri.iplist_collect_resolve_list',
                return_value=(
                    {'https://example.com/list': loc_opts},
                    {'example.com': host_opts},
                ),
            ) as collect_mock,
            mock.patch('foomuuri.active_sets', return_value=set()),
            mock.patch(
                'foomuuri.iplist_output_and_apply', return_value=2
            ) as apply_mock,
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.notify') as notify_mock,
        ):
            rc = foomuuri.command_iplist_refresh()

        # ret = 1 (unknown iplist) | 2 (apply error) == 3
        self.assertEqual(rc, 3)
        warn_mock.assert_called_once_with('Unknown iplist: @unknown')
        collect_mock.assert_called_once_with(iplists, {'@a', '@unknown'})
        cache.refresh_url_or_file.assert_called_once_with(
            'https://example.com/list', loc_opts
        )
        cache.resolve_hostnames.assert_called_once_with(
            {'example.com': host_opts}
        )
        # Non-root empty active_sets() falls back to all configured iplists
        apply_mock.assert_called_once_with(
            iplists, cache, {'@a', '@b'}, {'@a', '@unknown'}
        )
        self.assertEqual(
            notify_mock.call_args_list,
            [
                mock.call('EXTEND_TIMEOUT_USEC=120000000'),
                mock.call('READY=1'),
                mock.call('STOPPING=1'),
            ],
        )
