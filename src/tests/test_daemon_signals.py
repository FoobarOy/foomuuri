"""Unit tests for daemon signal handling and PID file cleanup."""
# pylint: disable=import-error

import copy
import os
import pathlib
import select
import signal
import socket
import tempfile
import types
import unittest
import unittest.mock

import foomuuri


class TestMonitorSignals(unittest.TestCase):
    """Test command_monitor() signal handling and PID file cleanup."""

    def setUp(self):
        """Save signal handlers and isolate global CONFIG and INTERNAL."""
        self.old_handlers = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        }
        self.config = copy.deepcopy(foomuuri.CONFIG)
        self.internal = copy.deepcopy(foomuuri.INTERNAL)
        self.enterContext(unittest.mock.patch('foomuuri.CONFIG', self.config))
        self.enterContext(
            unittest.mock.patch('foomuuri.INTERNAL', self.internal)
        )

    def tearDown(self):
        """Restore original signal handlers."""
        for sig, handler in self.old_handlers.items():
            signal.signal(sig, handler)

    def test_monitor_sigterm_wakes_select_and_cleans_pid(self):
        """SIGTERM wakes select() immediately, terminates targets, unlinks."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            self.config.run_dir = run_dir
            pid_file = run_dir / 'foomuuri-monitor.pid'
            targets = {'isp1': {'proc': None, 'statistics_interval': 0}}
            real_select = select.select
            sent = False
            select_results = []

            def trigger_sigterm_on_select(rlist, wlist, xlist, timeout):
                nonlocal sent
                if not sent:
                    sent = True
                    os.kill(os.getpid(), signal.SIGTERM)
                ready = real_select(rlist, wlist, xlist, timeout)
                select_results.append(ready[0])
                return ready

            with (
                unittest.mock.patch(
                    'foomuuri.minimal_config', return_value={}
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_targets', return_value=targets
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_groups', return_value={}
                ),
                unittest.mock.patch('foomuuri.daemonize'),
                unittest.mock.patch('foomuuri.verbose'),
                unittest.mock.patch('foomuuri.notify') as mock_notify,
                unittest.mock.patch('foomuuri.monitor_start_targets'),
                unittest.mock.patch(
                    'foomuuri.monitor_terminate_targets'
                ) as mock_terminate,
                unittest.mock.patch(
                    'select.select', side_effect=trigger_sigterm_on_select
                ),
            ):
                ret = foomuuri.command_monitor()

            self.assertEqual(ret, 0)
            self.assertEqual(len(select_results), 1)
            self.assertEqual(len(select_results[0]), 1)  # wakeup_fd ready
            self.assertFalse(pid_file.exists())
            mock_terminate.assert_called_once_with(targets)
            mock_notify.assert_any_call('READY=1')
            mock_notify.assert_any_call('STOPPING=1')

    def test_monitor_sighup_reloads_and_cleans_pid_when_no_targets(self):
        """SIGHUP reloads config and removes PID file if targets are empty."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            self.config.run_dir = run_dir
            pid_file = run_dir / 'foomuuri-monitor.pid'
            targets = {'isp1': {'proc': None, 'statistics_interval': 0}}
            target_configs = [targets, {}]
            seen_pid_during_run = []
            real_select = select.select
            sent = False

            def fake_start_targets(_targets, _groups):
                seen_pid_during_run.append(pid_file.exists())

            def trigger_sighup_on_select(rlist, wlist, xlist, timeout):
                nonlocal sent
                if not sent:
                    sent = True
                    os.kill(os.getpid(), signal.SIGHUP)
                return real_select(rlist, wlist, xlist, timeout)

            with (
                unittest.mock.patch(
                    'foomuuri.minimal_config', return_value={}
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_targets',
                    side_effect=target_configs,
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_groups', return_value={}
                ),
                unittest.mock.patch('foomuuri.daemonize'),
                unittest.mock.patch('foomuuri.verbose'),
                unittest.mock.patch('foomuuri.notify') as mock_notify,
                unittest.mock.patch(
                    'foomuuri.monitor_start_targets',
                    side_effect=fake_start_targets,
                ),
                unittest.mock.patch(
                    'foomuuri.monitor_terminate_targets'
                ) as mock_terminate,
                unittest.mock.patch(
                    'select.select', side_effect=trigger_sighup_on_select
                ),
            ):
                ret = foomuuri.command_monitor()

            self.assertEqual(ret, 0)
            self.assertEqual(seen_pid_during_run, [True])
            self.assertFalse(pid_file.exists())
            mock_terminate.assert_called_once_with(targets)
            mock_notify.assert_any_call('RELOADING=1')
            mock_notify.assert_any_call('STOPPING=1')

    def test_monitor_sigterm_during_sighup_reload_exits_cleanly(self):
        """SIGTERM arriving during SIGHUP config reload is not overwritten."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            self.config.run_dir = run_dir
            targets = {'isp1': {'statistics_interval': 0}}
            real_select = select.select
            reload_calls = 0

            def fake_minimal_config():
                nonlocal reload_calls
                reload_calls += 1
                if reload_calls == 2:
                    os.kill(os.getpid(), signal.SIGTERM)
                return {}

            def trigger_sighup_on_select(rlist, wlist, xlist, timeout):
                os.kill(os.getpid(), signal.SIGHUP)
                return real_select(rlist, wlist, xlist, timeout)

            with (
                unittest.mock.patch(
                    'foomuuri.minimal_config', side_effect=fake_minimal_config
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_targets', return_value=targets
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_groups', return_value={}
                ),
                unittest.mock.patch('foomuuri.daemonize'),
                unittest.mock.patch('foomuuri.verbose'),
                unittest.mock.patch('foomuuri.notify'),
                unittest.mock.patch('foomuuri.monitor_start_targets'),
                unittest.mock.patch(
                    'select.select', side_effect=trigger_sighup_on_select
                ) as mock_select,
            ):
                ret = foomuuri.command_monitor()

            self.assertEqual(ret, 0)
            self.assertEqual(reload_calls, 2)
            # Second reload must not re-enter select() after SIGTERM
            self.assertEqual(mock_select.call_count, 1)


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestDbusSignals(unittest.TestCase):
    """Test command_dbus() signal handling and PID file cleanup."""

    def setUp(self):
        """Save signal handlers and isolate global CONFIG and INTERNAL."""
        self.old_handlers = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        }
        self.config = copy.deepcopy(foomuuri.CONFIG)
        self.internal = copy.deepcopy(foomuuri.INTERNAL)
        self.enterContext(unittest.mock.patch('foomuuri.CONFIG', self.config))
        self.enterContext(
            unittest.mock.patch('foomuuri.INTERNAL', self.internal)
        )

    def tearDown(self):
        """Restore original signal handlers."""
        for sig, handler in self.old_handlers.items():
            signal.signal(sig, handler)

    def test_dbus_sigterm_stops_and_cleans_pid(self):
        """SIGTERM stops command_dbus(), tears down D-Bus, and unlinks PID."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            self.config.run_dir = run_dir
            self.config.dbus_firewalld = 'no'
            pid_file = run_dir / 'foomuuri-dbus.pid'
            seen_pid_during_run = []

            class FakeMainLoop:
                """Minimal GLib.MainLoop substitute."""

                def __init__(self):
                    self.quit_called = False

                @staticmethod
                def run():
                    """Record PID existence and trigger SIGTERM."""
                    seen_pid_during_run.append(pid_file.exists())
                    os.kill(os.getpid(), signal.SIGTERM)

                def quit(self):
                    """Record quit invocation."""
                    self.quit_called = True

            fake_glib = types.SimpleNamespace(MainLoop=FakeMainLoop)
            fake_gi_repo = types.SimpleNamespace(GLib=fake_glib)
            fake_gi = types.SimpleNamespace(repository=fake_gi_repo)
            fake_obj = unittest.mock.MagicMock()

            with (
                unittest.mock.patch.dict(
                    'sys.modules',
                    {
                        'gi': fake_gi,
                        'gi.repository': fake_gi_repo,
                        'gi.repository.GLib': fake_glib,
                    },
                ),
                unittest.mock.patch(
                    'foomuuri.minimal_config', return_value={}
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_zones', return_value={}
                ),
                unittest.mock.patch('foomuuri.daemonize'),
                unittest.mock.patch('foomuuri.verbose'),
                unittest.mock.patch('foomuuri.notify') as mock_notify,
                unittest.mock.patch('dbus.mainloop.glib.DBusGMainLoop'),
                unittest.mock.patch('dbus.SystemBus'),
                unittest.mock.patch('dbus.service.BusName'),
                unittest.mock.patch(
                    'foomuuri.DbusFoomuuri', return_value=fake_obj
                ),
            ):
                foomuuri.command_dbus()

            self.assertEqual(seen_pid_during_run, [True])
            self.assertFalse(pid_file.exists())
            fake_obj.remove_from_connection.assert_called_once()
            mock_notify.assert_any_call('READY=1')
            mock_notify.assert_any_call('STOPPING=1')

    def test_dbus_sigterm_before_mainloop_run_is_not_lost(self):
        """SIGTERM arriving before mainloop.run() skips entering the loop."""
        with tempfile.TemporaryDirectory() as tmpdir:
            self.config.run_dir = pathlib.PosixPath(tmpdir)
            self.config.dbus_firewalld = 'no'
            run_called = False

            class FakeMainLoop:
                """Fail if run() is entered after SIGTERM."""

                @staticmethod
                def run():
                    """Record unexpected mainloop entry."""
                    nonlocal run_called
                    run_called = True

                @staticmethod
                def quit():
                    """No-op quit stub."""

            def notify_with_early_sigterm(msg):
                if msg == 'READY=1':
                    os.kill(os.getpid(), signal.SIGTERM)

            fake_glib = types.SimpleNamespace(MainLoop=FakeMainLoop)
            fake_gi_repo = types.SimpleNamespace(GLib=fake_glib)
            fake_gi = types.SimpleNamespace(repository=fake_gi_repo)
            fake_obj = unittest.mock.MagicMock()

            with (
                unittest.mock.patch.dict(
                    'sys.modules',
                    {
                        'gi': fake_gi,
                        'gi.repository': fake_gi_repo,
                        'gi.repository.GLib': fake_glib,
                    },
                ),
                unittest.mock.patch(
                    'foomuuri.minimal_config', return_value={}
                ),
                unittest.mock.patch(
                    'foomuuri.parse_config_zones', return_value={}
                ),
                unittest.mock.patch('foomuuri.daemonize'),
                unittest.mock.patch('foomuuri.verbose'),
                unittest.mock.patch(
                    'foomuuri.notify', side_effect=notify_with_early_sigterm
                ),
                unittest.mock.patch('dbus.mainloop.glib.DBusGMainLoop'),
                unittest.mock.patch('dbus.SystemBus'),
                unittest.mock.patch('dbus.service.BusName'),
                unittest.mock.patch(
                    'foomuuri.DbusFoomuuri', return_value=fake_obj
                ),
            ):
                foomuuri.command_dbus()

            self.assertFalse(run_called)
            fake_obj.remove_from_connection.assert_called_once()


class TestDaemonize(unittest.TestCase):
    """Test daemonize() single-fork behavior and resource cleanup."""

    def test_daemonize_forks_only_once_across_reloads(self):
        """Re-applying CONFIG.fork on reload does not fork again."""
        with (
            unittest.mock.patch('foomuuri.CONFIG', foomuuri.Config(fork=1)),
            unittest.mock.patch('foomuuri.INTERNAL', foomuuri.Internal()),
            unittest.mock.patch('os.fork', return_value=0) as mock_fork,
            unittest.mock.patch('os.umask'),
            unittest.mock.patch('os.setsid'),
            unittest.mock.patch('os.open', return_value=99) as mock_open,
            unittest.mock.patch('os.dup2') as mock_dup2,
            unittest.mock.patch('os.close') as mock_close,
        ):
            foomuuri.daemonize()
            self.assertTrue(foomuuri.INTERNAL.daemonized)
            self.assertEqual(mock_fork.call_count, 2)
            mock_open.assert_called_once_with(os.devnull, os.O_RDWR)
            self.assertEqual(mock_dup2.call_count, 3)
            mock_close.assert_called_once_with(99)

            # Simulate SIGHUP reload re-applying --fork / fork 1
            foomuuri.CONFIG.fork = 1
            foomuuri.daemonize()
            self.assertEqual(mock_fork.call_count, 2)

    def test_daemonize_uses_os_exit_and_preserves_low_devnull_fd(self):
        """Parent exits with os._exit(0) and devnull <= 2 is not closed."""
        with (
            unittest.mock.patch('foomuuri.CONFIG', foomuuri.Config(fork=1)),
            unittest.mock.patch('foomuuri.INTERNAL', foomuuri.Internal()),
            unittest.mock.patch('os.fork', return_value=1234),
            unittest.mock.patch('os._exit', side_effect=SystemExit) as mock_ex,
            self.assertRaises(SystemExit),
        ):
            foomuuri.daemonize()
        mock_ex.assert_called_once_with(0)

        with (
            unittest.mock.patch('foomuuri.CONFIG', foomuuri.Config(fork=1)),
            unittest.mock.patch('foomuuri.INTERNAL', foomuuri.Internal()),
            unittest.mock.patch('os.fork', return_value=0),
            unittest.mock.patch('os.umask'),
            unittest.mock.patch('os.setsid'),
            unittest.mock.patch('os.open', return_value=0),
            unittest.mock.patch('os.dup2') as mock_dup2,
            unittest.mock.patch('os.close') as mock_close,
        ):
            foomuuri.daemonize()
        self.assertEqual(
            mock_dup2.call_args_list,
            [
                unittest.mock.call(0, 0),
                unittest.mock.call(0, 1),
                unittest.mock.call(0, 2),
            ],
        )
        mock_close.assert_not_called()


class TestNotify(unittest.TestCase):
    """Test native sd_notify implementation via NOTIFY_SOCKET."""

    def test_notify_sends_to_unix_socket(self):
        """Filesystem NOTIFY_SOCKET receives the encoded notify payload."""
        with tempfile.TemporaryDirectory() as tmpdir:
            sock_path = str(pathlib.Path(tmpdir) / 'notify.sock')
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as srv:
                srv.bind(sock_path)
                srv.settimeout(1.0)
                with unittest.mock.patch.dict(
                    os.environ, {'NOTIFY_SOCKET': sock_path}
                ):
                    foomuuri.notify('READY=1')
                self.assertEqual(srv.recv(64), b'READY=1')

    def test_notify_abstract_socket(self):
        """Leading '@' in NOTIFY_SOCKET is converted to NUL abstract path."""
        mock_sock = unittest.mock.MagicMock()
        mock_sock.__enter__.return_value = mock_sock
        with (
            unittest.mock.patch.dict(
                os.environ, {'NOTIFY_SOCKET': '@foomuuri/notify'}
            ),
            unittest.mock.patch(
                'socket.socket', return_value=mock_sock
            ) as mock_cls,
        ):
            foomuuri.notify('STOPPING=1')
        self.assertEqual(
            mock_cls.call_args_list,
            [unittest.mock.call(socket.AF_UNIX, socket.SOCK_DGRAM)],
        )
        self.assertEqual(
            mock_sock.sendto.call_args_list,
            [unittest.mock.call(b'STOPPING=1', '\0foomuuri/notify')],
        )

    def test_notify_ignores_unset_or_invalid_socket(self):
        """Missing, short, or non-Unix NOTIFY_SOCKET values are no-ops."""
        for value in (None, '', '/', '@', 'relative/sock', 'vsock:2:1234'):
            env = {} if value is None else {'NOTIFY_SOCKET': value}
            with (
                unittest.mock.patch.dict(os.environ, env, clear=True),
                unittest.mock.patch('socket.socket') as mock_cls,
            ):
                foomuuri.notify('READY=1')
            self.assertFalse(mock_cls.called)

    def test_notify_warns_on_oserror(self):
        """OSError while sending to NOTIFY_SOCKET logs a warning."""
        with (
            unittest.mock.patch.dict(
                os.environ, {'NOTIFY_SOCKET': '/nonexistent/foomuuri.sock'}
            ),
            unittest.mock.patch('foomuuri.warning') as mock_warning,
        ):
            foomuuri.notify('READY=1')
        mock_warning.assert_called_once()
        self.assertIn('READY=1', mock_warning.call_args[0][0])
