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
