"""Test iplist_output_values()."""

# pylint: disable=invalid-name,import-error

import copy
import time
import unittest.mock

import foomuuri
from foomuuri import INTERNAL as BASE_INTERNAL

from src.tests.test_iplist_cache_refresh import source_cache


@unittest.mock.patch(
    'foomuuri.INTERNAL', new_callable=lambda: copy.deepcopy(BASE_INTERNAL)
)
class TestIPListOutputValues(unittest.TestCase):
    """Test iplist_output_values()."""

    def setUp(self):
        """Prepare test fixtures."""
        self.now = int(time.time())
        self.url = 'https://foo.bar/iplist'

    @staticmethod
    def run_output(
        sources,
        cache,
        iplist_name,
        force=0,
        missing_ok=foomuuri.IPListSourceOptions.missing_ok,
    ):
        """Call iplist_output_values() with mocked IO."""
        foomuuri.INTERNAL.command = 'iplist'
        foomuuri.INTERNAL.force = force
        iplists = foomuuri.IPLists()
        options = foomuuri.IPListOptions()
        options.missing_ok = missing_ok
        iplists[iplist_name] = foomuuri.IPList(
            options=options,
            sources=sources,
        )
        update_only = {iplist_name}
        currently_active = {iplist_name}
        with (
            unittest.mock.patch('foomuuri.warning') as warning,
            unittest.mock.patch('foomuuri.fail') as fail,
            unittest.mock.patch('foomuuri.verbose') as verbose,
            unittest.mock.patch('foomuuri.OUT', new=[]),
        ):
            ret = foomuuri.iplist_output_values(
                iplists, cache, currently_active, update_only, True
            )
        return ret, warning, fail, verbose

    def test_set_single_missing_ok_empty(self, *_):
        """Test warning and rc 0 for missing_ok source with empty content."""
        cache = source_cache(self.url)
        ret, warning, fail, verbose = self.run_output(
            sources=[self.url],
            cache=cache,
            iplist_name='@foo',
            missing_ok=True,
        )
        self.assertEqual(ret, 0)
        warning.assert_called_once_with('Iplist "@foo" is empty')
        fail.assert_not_called()
        verbose.assert_not_called()

    def test_set_single_no_missing_ok_empty(self, *_):
        """Test fail and rc 2 for source with empty content."""
        cache = source_cache(self.url)
        ret, warning, fail, verbose = self.run_output(
            sources=[self.url],
            cache=cache,
            iplist_name='@foo',
        )
        self.assertEqual(ret, 2)
        fail.assert_called_once_with('Iplist "@foo" is empty', False)
        warning.assert_not_called()
        verbose.assert_not_called()

    def test_set_clean_soft(self, *_):
        """Test verbose skip update message with --soft (force<0)."""
        cache = source_cache(self.url)
        ret, warning, fail, verbose = self.run_output(
            sources=[self.url],
            cache=cache,
            iplist_name='@foo',
            force=-1,
        )
        self.assertEqual(ret, 0)
        warning.assert_not_called()
        fail.assert_not_called()
        verbose.assert_called_once_with(
            'Iplist "@foo" is clean, skipping update'
        )

    def test_set_dirty_soft_updates(self, *_):
        """Test dirty cache updates with --soft (force<0)."""
        cache = source_cache(self.url, ip={'10.0.0.1': self.now})
        cache[self.url]['dirty'] = True
        ret, warning, fail, verbose = self.run_output(
            sources=[self.url],
            cache=cache,
            iplist_name='@foo',
            force=-1,
        )
        self.assertEqual(ret, 0)
        warning.assert_not_called()
        fail.assert_not_called()
        verbose.assert_called_once_with('Updating iplist "@foo", 1 entries')

    def test_set_nonempty_updates(self, *_):
        """Test verbose update message for non-empty set."""
        cache = source_cache(self.url, ip={'10.0.0.1': self.now})
        ret, warning, fail, verbose = self.run_output(
            sources=[self.url],
            cache=cache,
            iplist_name='@foo',
        )
        self.assertEqual(ret, 0)
        warning.assert_not_called()
        fail.assert_not_called()
        verbose.assert_called_once_with('Updating iplist "@foo", 1 entries')

    def test_dynamic_iplist_not_flushed_on_refresh_only_on_flush(self, *_):
        """dynamic=yes sets skip flush on refresh/soft, flush on explicit."""
        iplists = foomuuri.IPLists(
            {
                '@banned': foomuuri.IPList(
                    options=foomuuri.IPListOptions(dynamic=True),
                    sources=['10.0.0.1'],
                )
            }
        )
        cache = foomuuri.IPListSourceCache()
        for force in (0, -1):
            with self.subTest(force=force):
                foomuuri.INTERNAL.force = force
                out_buf: list[str] = []
                with (
                    unittest.mock.patch('foomuuri.OUT', out_buf),
                    unittest.mock.patch('foomuuri.verbose'),
                ):
                    ret = foomuuri.iplist_output_values(
                        iplists, cache, {'@banned'}, {'@banned'}, True
                    )
                self.assertEqual(ret, 0)
                self.assertNotIn('flush set inet foomuuri banned_4', out_buf)
                self.assertNotIn('flush set inet foomuuri banned_6', out_buf)
                self.assertIn('add element inet foomuuri banned_4 {', out_buf)

        out_flush: list[str] = []
        foomuuri.INTERNAL.force = 0
        with (
            unittest.mock.patch('foomuuri.OUT', out_flush),
            unittest.mock.patch('foomuuri.verbose'),
        ):
            ret = foomuuri.iplist_output_values(
                iplists,
                cache,
                {'@banned'},
                {'@banned'},
                True,
                flush_dynamic=True,
            )
        self.assertEqual(ret, 0)
        self.assertIn('flush set inet foomuuri banned_4', out_flush)
        self.assertIn('flush set inet foomuuri banned_6', out_flush)


class TestIPListOutputAndApply(unittest.TestCase):
    """Test iplist_output_and_apply()."""

    def test_writes_cache_on_nft_success(self):
        """Cache is written after nft succeeds."""
        iplists = foomuuri.IPLists()
        cache = unittest.mock.MagicMock()
        out = ['add element inet foomuuri foo_4 { 10.0.0.1 }']
        with (
            unittest.mock.patch('foomuuri.OUT', out),
            unittest.mock.patch(
                'foomuuri.iplist_output_values', return_value=0
            ),
            unittest.mock.patch(
                'foomuuri.run_program_rc', return_value=0
            ) as mock_run,
            unittest.mock.patch('foomuuri.fail') as mock_fail,
        ):
            ret = foomuuri.iplist_output_and_apply(
                iplists, cache, {'@foo'}, {'@foo'}
            )
        self.assertEqual(ret, 0)
        mock_run.assert_called_once()
        mock_fail.assert_not_called()
        cache.write.assert_called_once_with(iplists)

    def test_skips_cache_write_on_nft_failure(self):
        """Cache is not written when nftables update fails."""
        iplists = foomuuri.IPLists()
        cache = unittest.mock.MagicMock()
        out = ['add element inet foomuuri foo_4 { 10.0.0.1 }']
        with (
            unittest.mock.patch('foomuuri.OUT', out),
            unittest.mock.patch(
                'foomuuri.iplist_output_values', return_value=0
            ),
            unittest.mock.patch(
                'foomuuri.run_program_rc', return_value=1
            ) as mock_run,
            unittest.mock.patch('foomuuri.fail') as mock_fail,
        ):
            ret = foomuuri.iplist_output_and_apply(
                iplists, cache, {'@foo'}, {'@foo'}
            )
        self.assertEqual(ret, 1)
        mock_run.assert_called_once()
        mock_fail.assert_called_once_with(
            'Failed to update iplists, nftables error code 1', False
        )
        cache.write.assert_not_called()

    def test_skips_nft_and_cache_when_out_empty(self):
        """No nft call or cache write when there are no updates."""
        iplists = foomuuri.IPLists()
        cache = unittest.mock.MagicMock()
        with (
            unittest.mock.patch('foomuuri.OUT', []),
            unittest.mock.patch(
                'foomuuri.iplist_output_values', return_value=2
            ),
            unittest.mock.patch('foomuuri.run_program_rc') as mock_run,
        ):
            ret = foomuuri.iplist_output_and_apply(
                iplists, cache, {'@foo'}, {'@foo'}
            )
        self.assertEqual(ret, 2)
        mock_run.assert_not_called()
        cache.write.assert_not_called()
