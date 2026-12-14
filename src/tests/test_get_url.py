"""Unit tests for get_url()."""
# pylint: disable=import-error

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
    def _options(max_size=1024):
        """Return IPListSourceOptions with specified max_size."""
        options = foomuuri.IPListSourceOptions()
        options.max_size = max_size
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
