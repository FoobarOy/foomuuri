"""Unit tests for daemon signal handling and PID file cleanup."""
# pylint: disable=import-error

import os
import pathlib
import signal
import tempfile
import threading
import time
import types
import unittest
import unittest.mock

import foomuuri


class TestMonitorSignals(unittest.TestCase):
    """Test command_monitor() signal handling and PID file cleanup."""

    def setUp(self):
        """Save original signal handlers."""
        self.old_handlers = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        }

    def tearDown(self):
        """Restore original signal handlers."""
        for sig, handler in self.old_handlers.items():
            signal.signal(sig, handler)

    def test_monitor_sigterm_wakes_select_and_cleans_pid(self):
        """SIGTERM wakes select() immediately, terminates targets, unlinks."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            pid_file = run_dir / 'foomuuri-monitor.pid'
            targets = {'isp1': {'proc': None, 'statistics_interval': 0}}

            sent = False

            def fake_start_targets(_targets, _groups):
                nonlocal sent
                # Trigger SIGTERM shortly after entering select()
                if not sent:
                    sent = True
                    threading.Timer(
                        0.1, lambda: os.kill(os.getpid(), signal.SIGTERM)
                    ).start()

            with (
                unittest.mock.patch('foomuuri.CONFIG.run_dir', run_dir),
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
                unittest.mock.patch(
                    'foomuuri.monitor_start_targets',
                    side_effect=fake_start_targets,
                ),
                unittest.mock.patch(
                    'foomuuri.monitor_terminate_targets'
                ) as mock_terminate,
            ):
                t0 = time.monotonic()
                ret = foomuuri.command_monitor()
                elapsed = time.monotonic() - t0

            self.assertEqual(ret, 0)
            self.assertLess(elapsed, 2.0)
            self.assertFalse(pid_file.exists())
            mock_terminate.assert_called_once_with(targets)
            mock_notify.assert_any_call('READY=1')
            mock_notify.assert_any_call('STOPPING=1')

    def test_monitor_sighup_reloads_and_cleans_pid_when_no_targets(self):
        """SIGHUP reloads config and removes PID file if targets are empty."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
            pid_file = run_dir / 'foomuuri-monitor.pid'
            targets = {'isp1': {'proc': None, 'statistics_interval': 0}}
            target_configs = [targets, {}]
            seen_pid_during_run = []
            sent = False

            def fake_start_targets(_targets, _groups):
                nonlocal sent
                seen_pid_during_run.append(pid_file.exists())
                if not sent:
                    sent = True
                    threading.Timer(
                        0.05, lambda: os.kill(os.getpid(), signal.SIGHUP)
                    ).start()

            with (
                unittest.mock.patch('foomuuri.CONFIG.run_dir', run_dir),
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
            ):
                ret = foomuuri.command_monitor()

            self.assertEqual(ret, 0)
            self.assertEqual(seen_pid_during_run, [True])
            self.assertFalse(pid_file.exists())
            mock_terminate.assert_called_once_with(targets)
            mock_notify.assert_any_call('RELOADING=1')
            mock_notify.assert_any_call('STOPPING=1')


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestDbusSignals(unittest.TestCase):
    """Test command_dbus() signal handling and PID file cleanup."""

    def setUp(self):
        """Save original signal handlers."""
        self.old_handlers = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        }

    def tearDown(self):
        """Restore original signal handlers."""
        for sig, handler in self.old_handlers.items():
            signal.signal(sig, handler)

    def test_dbus_sigterm_stops_and_cleans_pid(self):
        """SIGTERM stops command_dbus(), tears down D-Bus, and unlinks PID."""
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = pathlib.PosixPath(tmpdir)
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
                unittest.mock.patch('foomuuri.CONFIG.run_dir', run_dir),
                unittest.mock.patch('foomuuri.CONFIG.dbus_firewalld', 'no'),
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
