"""Unit tests for get_file()."""
# pylint: disable=import-error

import pathlib
import tempfile
import unittest
from unittest import mock

import foomuuri


class TestGetFile(unittest.TestCase):
    """Test get_file() local iplist file reader."""

    @staticmethod
    def _options(missing_ok: bool = False) -> foomuuri.IPListSourceOptions:
        """Build IPListSourceOptions with desired missing_ok flag."""
        options = foomuuri.IPListSourceOptions()
        options.missing_ok = missing_ok
        return options

    def test_single_file_and_filter_suffix_stripped(self):
        """Read a single file and strip any trailing |filter spec."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / 'ips.json'
            path.write_text('{"ips": ["10.0.0.1"]}\n', encoding='utf-8')
            result = foomuuri.get_file(f'{path}|json:.ips[]', self._options())
            self.assertEqual(result, '\n{"ips": ["10.0.0.1"]}\n')

    def test_glob_reads_files_in_sorted_order(self):
        """Wildcard pattern concatenates matching files in sorted order."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base = pathlib.Path(tmpdir)
            (base / '20-second.txt').write_text('10.0.0.2\n', encoding='utf-8')
            (base / '10-first.txt').write_text('10.0.0.1\n', encoding='utf-8')
            (base / 'other.log').write_text('192.0.2.1\n', encoding='utf-8')

            result = foomuuri.get_file(f'{base}/*.txt', self._options())
            self.assertEqual(result, '\n10.0.0.1\n\n10.0.0.2\n')

    @mock.patch('foomuuri.warning')
    def test_missing_file_warns_unless_missing_ok(self, warn_mock):
        """Missing file warns when missing_ok=False and is silent when True."""
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = f'{tmpdir}/does-not-exist.txt'
            result = foomuuri.get_file(
                f'{missing}|shell:cat', self._options(missing_ok=False)
            )
            self.assertIsNone(result)
            warn_mock.assert_called_once_with(
                f'Can\'t read iplist file "{missing}": No such file'
            )

            warn_mock.reset_mock()
            result = foomuuri.get_file(missing, self._options(missing_ok=True))
            self.assertIsNone(result)
            warn_mock.assert_not_called()

    @mock.patch('foomuuri.warning')
    def test_permission_error_warns_and_returns_none(self, warn_mock):
        """PermissionError during read_text logs warning and returns None."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / 'secret.txt'
            path.write_text('10.0.0.1\n', encoding='utf-8')
            with mock.patch.object(
                pathlib.Path,
                'read_text',
                side_effect=PermissionError('Permission denied'),
            ):
                result = foomuuri.get_file(str(path), self._options())
            self.assertIsNone(result)
            warn_mock.assert_called_once_with(
                f'Can\'t read iplist file "{path}": Permission denied'
            )
