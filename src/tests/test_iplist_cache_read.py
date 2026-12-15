"""Test IPListSourceCache.read()."""

# pylint: disable=invalid-name,import-error

import json
import time
import unittest.mock

import foomuuri


class TestIPListSourceCacheRead(unittest.TestCase):
    """Test IPListSourceCache.read()."""

    def setUp(self):
        """Define common cache read data."""
        self.filename = unittest.mock.Mock()
        self.now = int(time.time())
        self.iplists = foomuuri.IPLists()
        self.iplists['@known'] = foomuuri.IPList()

    def _read(self, data, sources):
        """Read cache using common fixtures helper."""
        self.filename.read_text.return_value = json.dumps(data)
        self.iplists['@known'].sources = sources
        with (
            unittest.mock.patch(
                'foomuuri.state_file', return_value=self.filename
            ),
            unittest.mock.patch('foomuuri.verbose') as verbose,
        ):
            cache = foomuuri.IPListSourceCache.read(self.iplists)
        return cache, verbose

    def test_cache_read_prunes_sources(self):
        """Test cache read removes legacy and unconfigured sources."""
        data = {
            '@unknown': {
                'ip': {'10.0.0.1': foomuuri.IPListSourceCache.expire_never},
            },
            'manual.@unknown': {
                'ip': {'10.0.0.2': foomuuri.IPListSourceCache.expire_never},
            },
            'manual.@known': {
                'ip': {'10.0.0.4': foomuuri.IPListSourceCache.expire_never},
                'refresh': 1,
            },
            'broken': {'dirty': False},
            '@known': {
                'ip': {'10.0.0.3': foomuuri.IPListSourceCache.expire_never},
                'refresh': 1,
            },
            'https://foo.bar/removed.txt': {
                'ip': {'10.0.0.9': foomuuri.IPListSourceCache.expire_never},
                'refresh': 100,
            },
            'https://foo.bar/empty.txt': {
                'ip': {},
                'refresh': 100,
            },
            'manual.@empty': {
                'ip': {},
                'refresh': 100,
            },
        }
        cache, verbose = self._read(
            data,
            [
                'https://foo.bar/empty.txt',
                'https://foo.bar/empty2.txt',
                'https://foo.bar/list2.txt',
            ],
        )
        verbose.assert_has_calls(
            [
                unittest.mock.call(
                    'Deleting legacy iplist "@unknown" from cache'
                ),
                unittest.mock.call(
                    'Deleting source "manual.@unknown" from cache, '
                    'not in config'
                ),
                unittest.mock.call(
                    'Deleting source "broken" from cache, not in config'
                ),
                unittest.mock.call(
                    'Deleting legacy iplist "@known" from cache'
                ),
                unittest.mock.call(
                    'Deleting source "https://foo.bar/removed.txt" '
                    'from cache, not in config',
                ),
                unittest.mock.call(
                    'Deleting source "manual.@empty" from cache, '
                    'not in config',
                ),
            ]
        )
        self.assertEqual(verbose.call_count, 6)

        self.assertEqual(
            cache,
            {
                'manual.@known': {
                    'ip': {
                        '10.0.0.4': foomuuri.IPListSourceCache.expire_never
                    },
                    'refresh': 1,
                },
                'https://foo.bar/empty.txt': {
                    'ip': {},
                    'refresh': 100,
                },
            },
        )

    def test_cache_read_removes_expired_addresses(self):
        """Test cache read removes expired addresses."""
        data = {
            'https://foo.bar/list.txt': {
                'ip': {
                    '10.0.0.1': 0,
                    '10.0.0.2': self.now,
                    '10.0.0.3': self.now + 3600,
                },
                'refresh': 1,
            },
        }
        cache, verbose = self._read(
            data,
            [
                'https://foo.bar/list.txt',
            ],
        )
        verbose.assert_has_calls(
            [
                unittest.mock.call(
                    'Deleting expired iplist "https://foo.bar/list.txt" '
                    'entry "10.0.0.1"'
                ),
                unittest.mock.call(
                    'Deleting expired iplist "https://foo.bar/list.txt" '
                    'entry "10.0.0.2"'
                ),
            ]
        )
        self.assertEqual(verbose.call_count, 2)
        self.assertEqual(
            cache,
            {
                'https://foo.bar/list.txt': {
                    'ip': {'10.0.0.3': self.now + 3600},
                    'refresh': 1,
                },
            },
        )

    def test_cache_read_broken_json_and_unicode_error_warn(self):
        """Warn and return empty cache on broken JSON or invalid UTF-8."""
        cases = (
            ('broken_json', '{invalid json', None),
            (
                'unicode_error',
                None,
                UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start'),
            ),
        )
        for label, ret_val, side_effect in cases:
            with self.subTest(case=label):
                self.filename.read_text.return_value = ret_val
                self.filename.read_text.side_effect = side_effect
                with (
                    unittest.mock.patch(
                        'foomuuri.state_file', return_value=self.filename
                    ),
                    unittest.mock.patch('foomuuri.warning') as warn_mock,
                    unittest.mock.patch('foomuuri.fail') as fail_mock,
                ):
                    cache = foomuuri.IPListSourceCache.read(self.iplists)
                self.assertEqual(cache, {})
                warn_mock.assert_called_once()
                self.assertIn(
                    'Broken JSON format:', warn_mock.call_args.args[0]
                )
                fail_mock.assert_not_called()

    def test_cache_read_os_error_fails(self):
        """Call fail() when reading cache raises a non-missing OSError."""
        self.filename.read_text.side_effect = PermissionError(
            'Permission denied'
        )
        with (
            unittest.mock.patch(
                'foomuuri.state_file', return_value=self.filename
            ),
            unittest.mock.patch(
                'foomuuri.fail', side_effect=SystemExit
            ) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.IPListSourceCache.read(self.iplists)
        fail_mock.assert_called_once()
        self.assertIn(
            "Can't read: Permission denied", fail_mock.call_args.args[0]
        )

    def test_cache_read_missing_file_returns_empty_cache(self):
        """Return empty cache without warnings when cache files are absent."""
        self.filename.read_text.side_effect = FileNotFoundError
        with (
            unittest.mock.patch(
                'foomuuri.state_file', return_value=self.filename
            ),
            unittest.mock.patch('foomuuri.warning') as warn_mock,
            unittest.mock.patch('foomuuri.fail') as fail_mock,
        ):
            cache = foomuuri.IPListSourceCache.read(self.iplists)
        self.assertEqual(cache, {})
        warn_mock.assert_not_called()
        fail_mock.assert_not_called()

    def test_cache_read_backfills_missing_refresh_timestamp(self):
        """Fill missing or None refresh timestamp with current wall time."""
        data = {
            'https://foo.bar/a.txt': {
                'ip': {'10.0.0.1': self.now + 3600},
            },
            'https://foo.bar/b.txt': {
                'ip': {'10.0.0.2': self.now + 3600},
                'refresh': None,
            },
        }
        before = int(time.time())
        cache, _ = self._read(
            data,
            ['https://foo.bar/a.txt', 'https://foo.bar/b.txt'],
        )
        after = int(time.time())
        for src in ('https://foo.bar/a.txt', 'https://foo.bar/b.txt'):
            self.assertGreaterEqual(cache[src]['refresh'], before)
            self.assertLessEqual(cache[src]['refresh'], after)
