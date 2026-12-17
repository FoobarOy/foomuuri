"""Unit tests for apply_final(), parse_config_hook(), and signal_childs()."""
# pylint: disable=import-error

import copy
import pathlib
import shutil
import signal
import tempfile
import unittest
from unittest import mock

import foomuuri


class _IsolatedStateTestCase(unittest.TestCase):
    """Base test case isolating CONFIG, INTERNAL, and temporary state dir."""

    def setUp(self):
        """Patch CONFIG and INTERNAL with copies using a temporary dir."""
        self.tmp_path = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp_path)
        self.config = copy.deepcopy(foomuuri.CONFIG)
        self.config.state_dir = self.tmp_path
        self.config.run_dir = self.tmp_path
        self.internal = copy.deepcopy(foomuuri.INTERNAL)
        self.internal.command = 'start'
        self.internal.root_power = True
        self.enterContext(mock.patch('foomuuri.CONFIG', self.config))
        self.enterContext(mock.patch('foomuuri.INTERNAL', self.internal))


class TestParseConfigHook(_IsolatedStateTestCase):
    """Test parse_config_hook()."""

    def test_valid_hooks_stored_in_internal(self):
        """Supported hook names are popped from config into INTERNAL."""
        config = {
            'hook': [
                ('f:1: ', ['post_start', '/usr/bin/post-start', '--ok']),
                ('f:2: ', ['post_stop', '/usr/bin/post-stop']),
                ('f:3: ', ['pre_start', '/usr/bin/pre-start']),
                ('f:4: ', ['pre_stop', '/usr/bin/pre-stop']),
            ],
        }
        foomuuri.parse_config_hook(config)
        self.assertNotIn('hook', config)
        self.assertEqual(self.internal.pre_start, ['/usr/bin/pre-start'])
        self.assertEqual(
            self.internal.post_start, ['/usr/bin/post-start', '--ok']
        )
        self.assertEqual(self.internal.pre_stop, ['/usr/bin/pre-stop'])
        self.assertEqual(self.internal.post_stop, ['/usr/bin/post-stop'])

    def test_missing_hook_section_is_noop(self):
        """Config without hook{} leaves INTERNAL unchanged."""
        config = {}
        foomuuri.parse_config_hook(config)
        self.assertIsNone(self.internal.get('pre_start'))
        self.assertIsNone(self.internal.get('post_start'))

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_unknown_hook_fails(self, fail_mock):
        """Unknown hook name triggers fail()."""
        config = {'hook': [('f:9: ', ['pre_reload', '/bin/true'])]}
        with self.assertRaises(SystemExit):
            foomuuri.parse_config_hook(config)
        fail_mock.assert_called_once_with(
            'f:9: Unknown hook: pre_reload /bin/true'
        )


class TestSignalChilds(_IsolatedStateTestCase):
    """Test signal_childs()."""

    @mock.patch('os.kill')
    def test_signals_both_daemons(self, kill_mock):
        """Send SIGHUP to both dbus and monitor PIDs when present."""
        (self.tmp_path / 'foomuuri-dbus.pid').write_text(
            '1111\n', encoding='utf-8'
        )
        (self.tmp_path / 'foomuuri-monitor.pid').write_text(
            '2222\n', encoding='utf-8'
        )
        foomuuri.signal_childs()
        self.assertEqual(
            kill_mock.call_args_list,
            [
                mock.call(1111, signal.SIGHUP),
                mock.call(2222, signal.SIGHUP),
            ],
        )

    @mock.patch('os.kill')
    def test_ignores_missing_and_invalid_pid_files(self, kill_mock):
        """Skip missing or non-numeric PID files and still signal the other."""
        (self.tmp_path / 'foomuuri-dbus.pid').write_text(
            'not-a-pid\n', encoding='utf-8'
        )
        (self.tmp_path / 'foomuuri-monitor.pid').write_text(
            '3333', encoding='utf-8'
        )
        foomuuri.signal_childs()
        kill_mock.assert_called_once_with(3333, signal.SIGHUP)

    @mock.patch('os.kill')
    def test_ignores_non_positive_pids(self, kill_mock):
        """Never call os.kill() for pid <= 0 (0, -1, -pgid)."""
        for bad_pid in ('0\n', '-1\n', '-42\n'):
            with self.subTest(bad_pid=bad_pid.strip()):
                kill_mock.reset_mock()
                (self.tmp_path / 'foomuuri-dbus.pid').write_text(
                    bad_pid, encoding='utf-8'
                )
                foomuuri.signal_childs()
                kill_mock.assert_not_called()

    @mock.patch('os.kill', side_effect=ProcessLookupError)
    def test_suppresses_oserror_on_stale_pid(self, kill_mock):
        """Stale PID raising OSError does not abort signal_childs()."""
        (self.tmp_path / 'foomuuri-dbus.pid').write_text(
            '99999', encoding='utf-8'
        )
        foomuuri.signal_childs()
        kill_mock.assert_called_once_with(99999, signal.SIGHUP)

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_permission_error_fails(self, fail_mock):
        """PermissionError reading PID file calls fail()."""
        pid_file = self.tmp_path / 'foomuuri-dbus.pid'
        pid_file.write_text('1234', encoding='utf-8')
        with (
            mock.patch.object(
                pathlib.Path,
                'read_text',
                side_effect=PermissionError('denied'),
            ),
            self.assertRaises(SystemExit),
        ):
            foomuuri.signal_childs()
        fail_mock.assert_called_once_with(
            f"File {pid_file}: Can't read: denied"
        )


class TestApplyFinal(_IsolatedStateTestCase):
    """Test apply_final() for check, start, stop, hooks, and error paths."""

    @staticmethod
    def _prepare_files(next_text='new rules\n', good_text=None):
        """Create next.fw (and optional good.fw) in state_dir."""
        next_file = foomuuri.state_file('next_file')
        good_file = foomuuri.state_file('good_file')
        next_file.write_text(next_text, encoding='utf-8')
        if good_text is not None:
            good_file.write_text(good_text, encoding='utf-8')
        return next_file, good_file

    @mock.patch('foomuuri.signal_childs')
    @mock.patch('foomuuri.verbose')
    @mock.patch('foomuuri.run_program_rc', return_value=0)
    def test_check_as_root_succeeds(self, run_mock, verbose_mock, signal_mock):
        """Check as root runs nft --check and does not rename next.fw."""
        self.internal.command = 'check'
        self.internal.root_power = True
        next_file, good_file = self._prepare_files(good_text='old good\n')

        ret = foomuuri.apply_final()

        self.assertEqual(ret, 0)
        run_mock.assert_called_once_with(
            ['nft', '--check', '--file', next_file]
        )
        verbose_mock.assert_called_once_with('check success', 0)
        signal_mock.assert_not_called()
        self.assertTrue(next_file.exists())
        self.assertEqual(good_file.read_text(encoding='utf-8'), 'old good\n')

    @mock.patch('foomuuri.fail')
    @mock.patch('foomuuri.run_program_rc', return_value=3)
    def test_check_as_root_fails(self, run_mock, fail_mock):
        """Failed nft --check reports error non-fatally and returns code."""
        self.internal.command = 'check'
        self.internal.root_power = True
        next_file, _ = self._prepare_files()

        ret = foomuuri.apply_final()

        self.assertEqual(ret, 3)
        run_mock.assert_called_once_with(
            ['nft', '--check', '--file', next_file]
        )
        fail_mock.assert_called_once_with(
            'nft failed to check ruleset, error code 3', False
        )

    @mock.patch('foomuuri.warning')
    @mock.patch('foomuuri.run_program_rc')
    def test_check_without_root_skips_nft(self, run_mock, warn_mock):
        """Check without root skips nft --check, warns, and returns 0."""
        self.internal.command = 'check'
        self.internal.root_power = False
        self._prepare_files()

        ret = foomuuri.apply_final()

        self.assertEqual(ret, 0)
        run_mock.assert_not_called()
        warn_mock.assert_called_once_with(
            'Not running as "root", skipping "nft check"'
        )

    def test_start_success_runs_hooks_replaces_good_and_signals(self):
        """Start runs pre_start, nft, replace, signal_childs, post_start."""
        self.internal.command = 'start'
        self.internal.pre_start = ['/bin/pre-start']
        self.internal.post_start = ['/bin/post-start']
        next_file, good_file = self._prepare_files(
            next_text='new rules\n', good_text='old rules\n'
        )
        events = []

        def fake_run(args, **kwargs):
            events.append(('run', args, kwargs))
            return 0

        def fake_signal():
            # good.fw must already be atomically replaced before signaling
            events.append(('signal', good_file.read_text(encoding='utf-8')))

        with (
            mock.patch('foomuuri.run_program_rc', side_effect=fake_run),
            mock.patch('foomuuri.signal_childs', side_effect=fake_signal),
            mock.patch('foomuuri.verbose') as verbose_mock,
        ):
            ret = foomuuri.apply_final()

        self.assertEqual(ret, 0)
        self.assertFalse(next_file.exists())
        self.assertEqual(good_file.read_text(encoding='utf-8'), 'new rules\n')
        self.assertEqual(
            events,
            [
                ('run', ['/bin/pre-start'], {}),
                ('run', ['nft', '--file', next_file], {'print_output': False}),
                ('signal', 'new rules\n'),
                ('run', ['/bin/post-start'], {}),
            ],
        )
        verbose_mock.assert_called_once_with('start success', 0)

    @mock.patch('foomuuri.signal_childs')
    @mock.patch('foomuuri.fail')
    def test_start_nft_failure_keeps_good_and_skips_post_hook(
        self, fail_mock, signal_mock
    ):
        """Failed nft load keeps good.fw and skips signal and post_start."""
        self.internal.command = 'start'
        self.internal.pre_start = ['/bin/pre-start']
        self.internal.post_start = ['/bin/post-start']
        next_file, good_file = self._prepare_files(
            next_text='broken rules\n', good_text='known good\n'
        )
        calls = []

        def fake_run(args, **_kwargs):
            calls.append(args)
            return 2 if args and args[0] == 'nft' else 0

        with mock.patch('foomuuri.run_program_rc', side_effect=fake_run):
            ret = foomuuri.apply_final()

        self.assertEqual(ret, 1)
        self.assertEqual(
            calls, [['/bin/pre-start'], ['nft', '--file', next_file]]
        )
        self.assertTrue(next_file.exists())
        self.assertEqual(good_file.read_text(encoding='utf-8'), 'known good\n')
        fail_mock.assert_called_once_with(
            'Failed to load ruleset to kernel, error code 2', False
        )
        signal_mock.assert_not_called()

    @mock.patch('foomuuri.signal_childs')
    @mock.patch('foomuuri.verbose')
    def test_stop_runs_stop_hooks_and_preserves_good_file(
        self, verbose_mock, signal_mock
    ):
        """Stop runs pre_stop/post_stop and does not overwrite good.fw."""
        self.internal.command = 'stop'
        self.internal.pre_stop = ['/bin/pre-stop']
        self.internal.post_stop = ['/bin/post-stop']
        next_file, good_file = self._prepare_files(
            next_text='delete table inet foomuuri\n', good_text='known good\n'
        )
        calls = []

        def fake_run(args, **_kwargs):
            calls.append(args)
            return 0

        with mock.patch('foomuuri.run_program_rc', side_effect=fake_run):
            ret = foomuuri.apply_final()

        self.assertEqual(ret, 0)
        self.assertEqual(
            calls,
            [
                ['/bin/pre-stop'],
                ['nft', '--file', next_file],
                ['/bin/post-stop'],
            ],
        )
        self.assertTrue(next_file.exists())
        self.assertEqual(good_file.read_text(encoding='utf-8'), 'known good\n')
        signal_mock.assert_called_once_with()
        verbose_mock.assert_called_once_with('stop success', 0)

    @mock.patch('foomuuri.verbose')
    @mock.patch('foomuuri.signal_childs')
    def test_start_without_hooks_succeeds(self, signal_mock, verbose_mock):
        """Start without configured hooks passes None cleanly to runner."""
        self.internal.command = 'start'
        next_file, good_file = self._prepare_files(next_text='rules\n')
        with mock.patch('foomuuri.run_program_rc', return_value=0) as run_mock:
            ret = foomuuri.apply_final()

        self.assertEqual(ret, 0)
        self.assertEqual(
            run_mock.call_args_list,
            [
                mock.call(None),
                mock.call(['nft', '--file', next_file], print_output=False),
                mock.call(None),
            ],
        )
        self.assertEqual(good_file.read_text(encoding='utf-8'), 'rules\n')
        signal_mock.assert_called_once_with()
        verbose_mock.assert_called_once_with('start success', 0)
