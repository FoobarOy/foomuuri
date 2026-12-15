"""Unit tests for get_url()."""
# pylint: disable=import-error

import sys
import typing
import unittest
from unittest import mock

import foomuuri

urllib3: typing.Any
try:
    import urllib3
except ImportError:
    urllib3 = None


@unittest.skipUnless(urllib3 is not None, 'urllib3 not installed')
class TestGetUrl(unittest.TestCase):
    """Test get_url() size enforcement, cleanup, and encoding checks."""

    @staticmethod
    def _options(max_size=1024, missing_ok=False):
        """Return IPListSourceOptions with specified max_size and flag."""
        options = foomuuri.IPListSourceOptions()
        options.max_size = max_size
        options.missing_ok = missing_ok
        return options

    @staticmethod
    def _mock_pool(response):
        """Return a PoolManager mock yielding response from request()."""
        pool = mock.MagicMock()
        pool.__enter__.return_value = pool
        pool.request.return_value = response
        return pool

    def test_success_sets_identity_and_disables_decode_content(self):
        """Send Accept-Encoding: identity with decode_content=False."""
        for headers in (
            {'content-length': '8'},
            {'content-length': '8', 'content-encoding': 'identity'},
        ):
            with self.subTest(headers=headers):
                response = mock.MagicMock()
                response.__enter__.return_value = response
                response.status = 200
                response.headers = headers
                response.stream.return_value = iter([b'10.0.0.1'])
                pool = self._mock_pool(response)

                with mock.patch('urllib3.PoolManager', return_value=pool):
                    result = foomuuri.get_url(
                        'https://example.test/ips|json:.', self._options()
                    )

                self.assertEqual(result, '10.0.0.1')
                self.assertEqual(
                    pool.request.call_args.kwargs['url'],
                    'https://example.test/ips',
                )
                self.assertEqual(
                    pool.request.call_args.kwargs['headers'],
                    {'Accept-Encoding': 'identity'},
                )
                self.assertFalse(
                    pool.request.call_args.kwargs['decode_content']
                )
                self.assertFalse(
                    pool.request.call_args.kwargs['preload_content']
                )
                response.drain_conn.assert_not_called()

    def test_content_length_exceeds_max_size_aborts_without_draining(self):
        """Oversized Content-Length aborts before reading or draining."""
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {'content-length': '2048'}
        pool = self._mock_pool(response)

        with (
            mock.patch('urllib3.PoolManager', return_value=pool),
            mock.patch('foomuuri.warning') as mock_warn,
        ):
            result = foomuuri.get_url(
                'https://example.test/huge', self._options()
            )

        self.assertIsNone(result)
        response.stream.assert_not_called()
        response.drain_conn.assert_not_called()
        mock_warn.assert_called_once()
        self.assertIn('exceeds 1024', mock_warn.call_args.args[0])

    def test_stream_exceeds_max_size_aborts_without_draining(self):
        """Chunked stream exceeding max_size stops early without draining."""
        chunks_read = 0

        def chunk_gen(_size):
            nonlocal chunks_read
            for _ in range(10):
                chunks_read += 1
                yield b'x' * 600

        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {}
        response.stream.side_effect = chunk_gen
        pool = self._mock_pool(response)

        with (
            mock.patch('urllib3.PoolManager', return_value=pool),
            mock.patch('foomuuri.warning') as mock_warn,
        ):
            result = foomuuri.get_url(
                'https://example.test/stream', self._options()
            )

        self.assertIsNone(result)
        self.assertEqual(chunks_read, 2)
        response.drain_conn.assert_not_called()
        mock_warn.assert_called_once()

    def test_compressed_response_rejected_without_reading_or_draining(self):
        """Unexpected Content-Encoding is rejected before reading body."""
        for encoding in ('gzip', 'br', 'deflate'):
            with self.subTest(encoding=encoding):
                response = mock.MagicMock()
                response.__enter__.return_value = response
                response.status = 200
                response.headers = {'content-encoding': encoding}
                pool = self._mock_pool(response)

                with (
                    mock.patch('urllib3.PoolManager', return_value=pool),
                    mock.patch('foomuuri.warning') as mock_warn,
                ):
                    result = foomuuri.get_url(
                        'https://example.test/compressed', self._options()
                    )

                self.assertIsNone(result)
                response.stream.assert_not_called()
                response.drain_conn.assert_not_called()
                mock_warn.assert_called_once()
                self.assertIn(
                    f'unsupported content-encoding: {encoding}',
                    mock_warn.call_args.args[0],
                )

    def test_non_200_status_and_invalid_content_length(self):
        """Reject non-200 status and non-numeric Content-Length header."""
        cases = (
            (404, {}, False, 'status code: 404'),
            (500, {}, True, None),
            (
                200,
                {'content-length': 'not-a-number'},
                False,
                'invalid literal',
            ),
        )
        for status, headers, missing_ok, expected_msg in cases:
            with self.subTest(
                status=status, headers=headers, missing_ok=missing_ok
            ):
                response = mock.MagicMock()
                response.__enter__.return_value = response
                response.status = status
                response.headers = headers
                pool = self._mock_pool(response)

                with (
                    mock.patch('urllib3.PoolManager', return_value=pool),
                    mock.patch('foomuuri.warning') as mock_warn,
                ):
                    result = foomuuri.get_url(
                        'https://example.test/list|missing-ok',
                        self._options(missing_ok=missing_ok),
                    )

                self.assertIsNone(result)
                response.stream.assert_not_called()
                if expected_msg is None:
                    mock_warn.assert_not_called()
                else:
                    mock_warn.assert_called_once()
                    self.assertIn(expected_msg, mock_warn.call_args.args[0])
                    self.assertIn(
                        '"https://example.test/list"',
                        mock_warn.call_args.args[0],
                    )

    def test_http_error_warns_unless_missing_ok(self):
        """Catch urllib3 HTTPError and respect missing_ok flag."""
        for missing_ok in (False, True):
            with self.subTest(missing_ok=missing_ok):
                pool = mock.MagicMock()
                pool.__enter__.return_value = pool
                pool.request.side_effect = urllib3.exceptions.HTTPError(
                    'connection timed out'
                )

                with (
                    mock.patch('urllib3.PoolManager', return_value=pool),
                    mock.patch('foomuuri.warning') as mock_warn,
                ):
                    result = foomuuri.get_url(
                        'https://example.test/down|shell:cat',
                        self._options(missing_ok=missing_ok),
                    )

                self.assertIsNone(result)
                if missing_ok:
                    mock_warn.assert_not_called()
                else:
                    mock_warn.assert_called_once_with(
                        "Can't download iplist URL "
                        '"https://example.test/down": connection timed out'
                    )

    def test_invalid_utf8_bytes_are_ignored(self):
        """Decode response body with utf-8 errors='ignore'."""
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {}
        response.stream.return_value = iter([b'10.0.0.1\xff\xfe\n'])
        pool = self._mock_pool(response)

        with mock.patch('urllib3.PoolManager', return_value=pool):
            result = foomuuri.get_url(
                'https://example.test/binary', self._options()
            )
        self.assertEqual(result, '10.0.0.1\n')


class TestGetUrlMissingUrllib3(unittest.TestCase):
    """Test get_url() ImportError path when urllib3 is unavailable."""

    def test_missing_urllib3_warns_and_returns_none(self):
        """Warn about missing python-urllib3 even when missing_ok=True."""
        options = foomuuri.IPListSourceOptions()
        options.missing_ok = True
        with (
            mock.patch.dict(sys.modules, {'urllib3': None}),
            mock.patch('foomuuri.warning') as mock_warn,
        ):
            result = foomuuri.get_url(
                'https://example.test/ips|missing-ok', options
            )

        self.assertIsNone(result)
        mock_warn.assert_called_once_with(
            'Can\'t download iplist URL "https://example.test/ips": '
            'No python-urllib3 installed'
        )
