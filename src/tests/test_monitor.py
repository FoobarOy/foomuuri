"""Unit tests for monitor subprocess management."""
# pylint: disable=import-error

import subprocess
import unittest
import unittest.mock

import foomuuri


class TestMonitorTerminate(unittest.TestCase):
    """Test monitor_close_target() and monitor_terminate_targets()."""

    def test_close_target_normal_exit(self):
        """Terminating a responsive process does not send SIGKILL."""
        proc = unittest.mock.MagicMock()
        targets = {'isp1': {'proc': proc, 'history_size': 3, 'time': [1.0]}}

        with (
            unittest.mock.patch('foomuuri.verbose'),
            unittest.mock.patch('foomuuri.monitor_update_target') as mock_upd,
        ):
            foomuuri.monitor_close_target(targets, {}, 'isp1')

        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=0.1)
        proc.kill.assert_not_called()
        proc.stdout.close.assert_called_once()
        self.assertIsNone(targets['isp1']['proc'])
        self.assertEqual(targets['isp1']['history'], [False, False, False])
        mock_upd.assert_called_once_with(targets, {}, 'isp1', False)

    def test_close_target_timeout_falls_back_to_kill(self):
        """TimeoutExpired triggers kill() instead of crashing monitor."""
        proc = unittest.mock.MagicMock()
        proc.wait.side_effect = [
            subprocess.TimeoutExpired('cmd', 0.1),
            0,
        ]
        targets = {'isp1': {'proc': proc, 'history_size': 2, 'time': [1.0]}}

        with (
            unittest.mock.patch('foomuuri.verbose'),
            unittest.mock.patch('foomuuri.monitor_update_target'),
        ):
            foomuuri.monitor_close_target(targets, {}, 'isp1')

        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()
        self.assertEqual(
            proc.wait.call_args_list,
            [
                unittest.mock.call(timeout=0.1),
                unittest.mock.call(timeout=1.0),
            ],
        )
        proc.stdout.close.assert_called_once()
        self.assertIsNone(targets['isp1']['proc'])

    def test_terminate_targets_mixed_and_persistent_timeout(self):
        """All targets are terminated and killed on timeout without raising."""
        fast = unittest.mock.MagicMock()
        slow = unittest.mock.MagicMock()
        slow.wait.side_effect = [
            subprocess.TimeoutExpired('slow', 0.1),
            subprocess.TimeoutExpired('slow', 1.0),
        ]
        targets = {
            'fast': {'proc': fast},
            'slow': {'proc': slow},
            'stopped': {'proc': None},
        }

        foomuuri.monitor_terminate_targets(targets)

        fast.terminate.assert_called_once()
        fast.kill.assert_not_called()
        fast.stdout.close.assert_called_once()
        self.assertIsNone(targets['fast']['proc'])

        slow.terminate.assert_called_once()
        slow.kill.assert_called_once()
        slow.stdout.close.assert_called_once()
        self.assertIsNone(targets['slow']['proc'])


class TestMonitorStateCommand(unittest.TestCase):
    """Test monitor_state_command() consecutive history count."""

    @staticmethod
    def _run_state_change(history, state):
        """Run monitor_state_command() and return logged status message."""
        cfg = {
            'state': state,
            'state_time': 100.0,
            'history_size': len(history),
            'history': history,
            'command_up': [],
            'command_down': [],
            'down_interval': 0,
        }
        with (
            unittest.mock.patch('foomuuri.verbose') as mock_verbose,
            unittest.mock.patch('foomuuri.monitor_run_command'),
        ):
            foomuuri.monitor_state_command({}, {}, cfg, 'target', 'isp1')
        return mock_verbose.call_args_list[0].args[0]

    def test_consecutive_count_full_history(self):
        """All matching entries report full history length."""
        msg = self._run_state_change([False] * 5, False)
        self.assertIn('consecutive_down 5, history_down 5', msg)

    def test_consecutive_count_partial_and_zero(self):
        """Partial and zero trailing matches report exact count."""
        msg = self._run_state_change([True, True, False, False, False], False)
        self.assertIn('consecutive_down 3, history_down 3', msg)

        msg = self._run_state_change([False, True, True], False)
        self.assertIn('consecutive_down 0, history_down 1', msg)

    def test_consecutive_count_empty_history(self):
        """Empty history reports 0 without raising UnboundLocalError."""
        msg = self._run_state_change([], True)
        self.assertIn('consecutive_up 0, history_up 0', msg)
