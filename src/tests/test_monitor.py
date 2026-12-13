"""Unit tests for monitor functionality."""
# pylint: disable=import-error

import subprocess
import time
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
            'state_time': 0.0,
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


class TestParseConfigMonitor(unittest.TestCase):
    """Test parse_config_targets() and parse_config_groups() validation."""

    def test_target_valid_and_statistics_interval_zero(self):
        """Valid positive values and statistics_interval 0 are accepted."""
        config = {
            'target isp1': [
                ('f:1: ', ['command', 'fping', '8.8.4.4']),
                ('f:2: ', ['history_size', '10']),
                ('f:3: ', ['history_up', '8']),
                ('f:4: ', ['history_down', '3']),
                ('f:5: ', ['consecutive_up', '2']),
                ('f:6: ', ['consecutive_down', '1']),
                ('f:7: ', ['statistics_size', '1']),
                ('f:8: ', ['statistics_interval', '0']),
                ('f:9: ', ['down_interval', '1']),
            ]
        }
        targets = foomuuri.parse_config_targets(config)
        self.assertEqual(targets['isp1']['statistics_interval'], 0)
        self.assertEqual(targets['isp1']['statistics_size'], 1)
        self.assertEqual(targets['isp1']['down_interval'], 1)
        self.assertEqual(targets['isp1']['proc_restart'], 0)
        self.assertEqual(targets['isp1']['time'], [])

    def test_target_positive_int_options_reject_non_positive(self):
        """Positive integer target options reject 0, negative, and non-int."""
        positive_keys = (
            'consecutive_up',
            'consecutive_down',
            'history_up',
            'history_down',
            'history_size',
            'statistics_size',
            'down_interval',
        )
        for key in positive_keys:
            for bad in ('0', '-1', 'abc'):
                with self.subTest(key=key, value=bad):
                    config = {
                        'target isp1': [
                            ('f:1: ', ['command', 'fping', '8.8.4.4']),
                            ('f:2: ', [key, bad]),
                        ]
                    }
                    with unittest.mock.patch(
                        'foomuuri.fail', side_effect=SystemExit
                    ) as mock_fail:
                        self.assertRaises(
                            SystemExit, foomuuri.parse_config_targets, config
                        )
                        mock_fail.assert_called_once_with(
                            f'f:2: Invalid value: {key} {bad}'
                        )

    def test_target_statistics_interval_rejects_negative_and_non_int(self):
        """statistics_interval rejects negative and non-int values."""
        for bad in ('-1', 'abc'):
            with self.subTest(value=bad):
                config = {
                    'target isp1': [
                        ('f:1: ', ['command', 'fping', '8.8.4.4']),
                        ('f:2: ', ['statistics_interval', bad]),
                    ]
                }
                with unittest.mock.patch(
                    'foomuuri.fail', side_effect=SystemExit
                ) as mock_fail:
                    self.assertRaises(
                        SystemExit, foomuuri.parse_config_targets, config
                    )
                    mock_fail.assert_called_once_with(
                        f'f:2: Invalid value: statistics_interval {bad}'
                    )

    def test_target_rejects_internal_keys(self):
        """Internal runtime keys are rejected as unknown config keywords."""
        for key in ('proc_restart', 'time'):
            with self.subTest(key=key):
                config = {
                    'target isp1': [
                        ('f:1: ', ['command', 'fping', '8.8.4.4']),
                        ('f:2: ', [key, '1']),
                    ]
                }
                with unittest.mock.patch(
                    'foomuuri.fail', side_effect=SystemExit
                ) as mock_fail:
                    self.assertRaises(
                        SystemExit, foomuuri.parse_config_targets, config
                    )
                    mock_fail.assert_called_once_with(
                        f'f:2: Unknown keyword: {key} 1'
                    )

    def test_group_down_interval_validation(self):
        """group{} down_interval accepts positive and rejects <= 0."""
        targets = {'isp1': {}}
        config = {
            'group isp': [
                ('f:1: ', ['target', 'isp1']),
                ('f:2: ', ['down_interval', '30']),
            ]
        }
        groups = foomuuri.parse_config_groups(config, targets)
        self.assertEqual(groups['isp']['down_interval'], 30)

        for bad in ('0', '-5', 'abc'):
            with self.subTest(value=bad):
                config = {
                    'group isp': [
                        ('f:1: ', ['target', 'isp1']),
                        ('f:2: ', ['down_interval', bad]),
                    ]
                }
                with unittest.mock.patch(
                    'foomuuri.fail', side_effect=SystemExit
                ) as mock_fail:
                    self.assertRaises(
                        SystemExit,
                        foomuuri.parse_config_groups,
                        config,
                        targets,
                    )
                    mock_fail.assert_called_once_with(
                        f'f:2: Invalid value: down_interval {bad}'
                    )


class TestMonitorMonotonicTimers(unittest.TestCase):
    """Test monitor timers use time.monotonic()."""

    def test_state_command_and_down_interval_use_monotonic(self):
        """state_time and last_down_interval use monotonic timestamps."""
        before = time.monotonic()
        cfg = {
            'state': False,
            'state_time': before - 10.0,
            'history_size': 2,
            'history': [False, False],
            'command_up': [],
            'command_down': [],
            'command_down_interval': [],
            'down_interval': 60,
        }
        with (
            unittest.mock.patch('foomuuri.verbose') as mock_verbose,
            unittest.mock.patch('foomuuri.monitor_run_command') as mock_run,
        ):
            foomuuri.monitor_state_command({}, {}, cfg, 'target', 'isp1')
            after = time.monotonic()

            self.assertGreaterEqual(cfg['state_time'], before)
            self.assertLessEqual(cfg['state_time'], after)
            self.assertEqual(cfg['last_down_interval'], cfg['state_time'])
            self.assertIn(
                'previous change was 00:00:10 ago',
                mock_verbose.call_args_list[0].args[0],
            )
            self.assertEqual(mock_run.call_count, 1)

            # Still within down_interval: should not trigger
            foomuuri.monitor_down_interval({}, {}, cfg, 'target', 'isp1')
            self.assertEqual(mock_run.call_count, 1)

            # Past down_interval: should trigger and update last_down_interval
            cfg['last_down_interval'] = before - 61.0
            before_interval = time.monotonic()
            foomuuri.monitor_down_interval({}, {}, cfg, 'target', 'isp1')
            after_interval = time.monotonic()
            self.assertEqual(mock_run.call_count, 2)
            self.assertGreaterEqual(cfg['last_down_interval'], before_interval)
            self.assertLessEqual(cfg['last_down_interval'], after_interval)

    def test_close_target_and_start_targets_use_monotonic(self):
        """proc_restart deadline uses monotonic time."""
        proc = unittest.mock.MagicMock()
        targets: dict = {
            'isp1': {
                'command': ['fping', '8.8.4.4'],
                'proc': proc,
                'history_size': 2,
                'proc_restart': 0.0,
                'time': [],
            }
        }
        before = time.monotonic()
        with (
            unittest.mock.patch('foomuuri.verbose'),
            unittest.mock.patch('foomuuri.monitor_update_target'),
        ):
            foomuuri.monitor_close_target(targets, {}, 'isp1')
        after = time.monotonic()

        self.assertGreaterEqual(targets['isp1']['proc_restart'], before + 30)
        self.assertLessEqual(targets['isp1']['proc_restart'], after + 30)

        with (
            unittest.mock.patch('foomuuri.verbose'),
            unittest.mock.patch('foomuuri.monitor_update_target'),
            unittest.mock.patch(
                'foomuuri.subprocess.Popen', side_effect=OSError('boom')
            ) as mock_popen,
        ):
            # Waiting for restart deadline -> Popen must not be called
            foomuuri.monitor_start_targets(targets, {})
            mock_popen.assert_not_called()

            # Deadline elapsed -> Popen is called and sets monotonic backoff
            targets['isp1']['proc_restart'] = 0
            before_err = time.monotonic()
            foomuuri.monitor_start_targets(targets, {})
            after_err = time.monotonic()
            mock_popen.assert_called_once()
            self.assertGreaterEqual(
                targets['isp1']['proc_restart'], before_err + 30
            )
            self.assertLessEqual(
                targets['isp1']['proc_restart'], after_err + 30
            )
