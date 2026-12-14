"""Unit tests for save_file()."""
# pylint: disable=import-error

import pathlib
import stat
import tempfile
import unittest
from unittest import mock

import foomuuri


class TestSaveFile(unittest.TestCase):
    """Test save_file() atomic 0600 temporary file writes and cleanup."""

    def test_writes_lines_and_dict_with_0600_mode(self):
        """Files are created with mode 0600 and replaced atomically."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target = pathlib.PosixPath(tmpdir) / 'state.txt'
            foomuuri.save_file(target, ['line1', 'line2'])
            self.assertEqual(
                target.read_text(encoding='utf-8'), 'line1\nline2\n'
            )
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(list(pathlib.Path(tmpdir).iterdir()), [target])

            foomuuri.save_file(target, {'a': 1})
            self.assertEqual(target.read_text(encoding='utf-8'), '{"a":1}')
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(list(pathlib.Path(tmpdir).iterdir()), [target])

    def test_dev_null_is_ignored(self):
        """Writing to /dev/null does not create temporary files."""
        with mock.patch('tempfile.NamedTemporaryFile') as mock_tmp:
            foomuuri.save_file(pathlib.PosixPath('/dev/null'), ['x'])
        self.assertFalse(mock_tmp.called)

    def test_missing_parent_dir_warns(self):
        """Missing parent directory logs a warning."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target = pathlib.PosixPath(tmpdir) / 'missing' / 'file.txt'
            with mock.patch('foomuuri.warning') as mock_warn:
                foomuuri.save_file(target, ['x'])
            mock_warn.assert_called_once()
            self.assertIn("Can't write", mock_warn.call_args.args[0])

    def test_replace_error_cleans_up_temp_file(self):
        """Temp file is unlinked if replace() fails."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target = pathlib.PosixPath(tmpdir) / 'file.txt'
            with (
                mock.patch.object(
                    pathlib.PosixPath,
                    'replace',
                    side_effect=PermissionError('denied'),
                ),
                mock.patch('foomuuri.fail', side_effect=SystemExit) as m_fail,
                self.assertRaises(SystemExit),
            ):
                foomuuri.save_file(target, ['x'])
            m_fail.assert_called_once()
            self.assertEqual(list(pathlib.Path(tmpdir).iterdir()), [])
