"""Unit tests for monitor functionality."""
# pylint: disable=import-error

import os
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

        with unittest.mock.patch('foomuuri.warning') as warn_mock:
            groups = foomuuri.parse_config_groups(
                {'group isp1': [('f:3: ', ['target', 'isp1'])]}, targets
            )
        self.assertIn('isp1', groups)
        warn_mock.assert_called_once_with(
            'f:3: Group "isp1" has the same name as a target'
        )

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

    def _assert_fail(self, func, *args) -> str:
        """Call func(*args), assert it invokes fail(), and return message."""
        with (
            unittest.mock.patch(
                'foomuuri.fail', side_effect=SystemExit
            ) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            func(*args)
        fail_mock.assert_called_once()
        return fail_mock.call_args.args[0]

    def test_target_missing_command_and_threshold_checks(self):
        """Reject missing command or threshold > history_size; warn on loop."""
        msg = self._assert_fail(
            foomuuri.parse_config_targets,
            {'target isp1': [('f:1: ', ['history_size', '10'])]},
        )
        self.assertEqual(
            msg, 'f:1: Missing "command" keyword in "target isp1"'
        )

        for key in (
            'consecutive_down',
            'consecutive_up',
            'history_down',
            'history_up',
        ):
            with self.subTest(key=key):
                cfg = {
                    'target isp1': [
                        ('f:1: ', ['command', 'fping', '8.8.4.4']),
                        ('f:2: ', ['history_size', '100']),
                        ('f:3: ', [key, '101']),
                    ]
                }
                msg = self._assert_fail(foomuuri.parse_config_targets, cfg)
                self.assertIn(f'{key} is larger than history_size', msg)

        # history_size 10 - history_up 6 >= history_down 4 -> loop warning
        cfg = {
            'target isp1': [
                ('f:1: ', ['command', 'fping', '8.8.4.4']),
                ('f:2: ', ['history_size', '10']),
                ('f:3: ', ['history_up', '6']),
                ('f:4: ', ['history_down', '4']),
                ('f:5: ', ['consecutive_up', '2']),
                ('f:6: ', ['consecutive_down', '2']),
            ]
        }
        with unittest.mock.patch('foomuuri.warning') as mock_warn:
            foomuuri.parse_config_targets(cfg)
        mock_warn.assert_called_once()
        self.assertIn('Possible up-down loop', mock_warn.call_args.args[0])

    def test_group_missing_or_undefined_target(self):
        """Reject group{} without target or referencing unknown target."""
        msg = self._assert_fail(
            foomuuri.parse_config_groups,
            {'group isp': [('f:1: ', ['down_interval', '60'])]},
            {},
        )
        self.assertEqual(msg, 'f:1: Missing "target" keyword in "group isp"')

        msg = self._assert_fail(
            foomuuri.parse_config_groups,
            {'group isp': [('f:2: ', ['target', 'ghost'])]},
            {'isp1': {}},
        )
        self.assertEqual(msg, 'f:2: Undefined target "ghost" in "group isp"')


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
                'previous change was 10s ago',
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


class TestMonitorParseLine(unittest.TestCase):
    """Test monitor_parse_line() across supported command output formats."""

    @staticmethod
    def _make_targets(statistics_size=5):
        """Return minimal targets dict for monitor_parse_line()."""
        return {
            'isp1': {
                'time': [],
                'statistics_size': statistics_size,
            }
        }

    def test_parses_ok_error_icmp_squiet_and_interval_lines(self):
        """Parse OK/ERROR, ICMP Unreachable, fping --squiet and --interval."""
        cases = (
            ('OK', True, 1),
            ('ERROR', False, None),
            (
                'ICMP Unreachable (Communication Administratively Prohibited)',
                False,
                None,
            ),
            (
                '8.8.4.4 : xmt/rcv/%loss = 1/1/0%, min/avg/max = 10/11/12.5',
                True,
                12.5,
            ),
            ('8.8.4.4 : xmt/rcv/%loss = 1/0/100%', False, None),
            (
                '8.8.4.4 : [0], 64 bytes, 14.5 ms (14.5 avg, 0% loss)',
                True,
                14.5,
            ),
            (
                '8.8.4.4 : [1], timed out (NaN avg, 100% loss)',
                False,
                None,
            ),
        )
        for line, expected_state, expected_ms in cases:
            with self.subTest(line=line):
                targets = self._make_targets()
                with (
                    unittest.mock.patch('foomuuri.verbose'),
                    unittest.mock.patch(
                        'foomuuri.monitor_update_target'
                    ) as upd_mock,
                ):
                    foomuuri.monitor_parse_line(targets, {}, 'isp1', line)
                upd_mock.assert_called_once_with(
                    targets, {}, 'isp1', expected_state
                )
                self.assertEqual(targets['isp1']['time'], [expected_ms])

    def test_ignores_unmatched_and_zero_xmt_lines(self):
        """Ignore 0/0/0% squiet lines and unrelated output."""
        for line in (
            '8.8.4.4 : xmt/rcv/%loss = 0/0/0%',
            'unrelated log output',
        ):
            with self.subTest(line=line):
                targets = self._make_targets()
                with (
                    unittest.mock.patch('foomuuri.verbose'),
                    unittest.mock.patch(
                        'foomuuri.monitor_update_target'
                    ) as upd_mock,
                ):
                    foomuuri.monitor_parse_line(targets, {}, 'isp1', line)
                upd_mock.assert_not_called()
                self.assertEqual(targets['isp1']['time'], [])

    def test_statistics_size_caps_recorded_times(self):
        """Keep only the newest statistics_size timing samples."""
        targets = self._make_targets(statistics_size=2)
        with (
            unittest.mock.patch('foomuuri.verbose'),
            unittest.mock.patch('foomuuri.monitor_update_target'),
        ):
            for ms in ('1.0', '2.0', '3.0'):
                line = (
                    f'8.8.4.4 : xmt/rcv/%loss = 1/1/0%, min/avg/max = 1/1/{ms}'
                )
                foomuuri.monitor_parse_line(targets, {}, 'isp1', line)
        self.assertEqual(targets['isp1']['time'], [2.0, 3.0])


class TestMonitorStateMachine(unittest.TestCase):
    """Test monitor_update_target() and monitor_update_groups()."""

    def test_update_target_startup_and_hysteresis(self):
        """Verify startup event, UP->DOWN (OR), down_interval, DOWN->UP."""
        targets = {
            'isp1': {
                'state': True,
                'history_size': 4,
                'history_up': 3,
                'history_down': 3,
                'consecutive_up': 2,
                'consecutive_down': 2,
            }
        }
        with (
            unittest.mock.patch('foomuuri.monitor_state_command') as cmd_mock,
            unittest.mock.patch('foomuuri.monitor_down_interval') as int_mock,
        ):
            # Startup reply initializes history and fires initial event
            foomuuri.monitor_update_target(targets, {}, 'isp1', True)
            self.assertEqual(targets['isp1']['history'], [True] * 4)
            self.assertTrue(targets['isp1']['state'])
            self.assertEqual(cmd_mock.call_count, 1)

            # Single False does not flip UP->DOWN yet
            foomuuri.monitor_update_target(targets, {}, 'isp1', False)
            self.assertTrue(targets['isp1']['state'])
            self.assertEqual(cmd_mock.call_count, 1)

            # Second consecutive False hits consecutive_down=2 -> DOWN
            foomuuri.monitor_update_target(targets, {}, 'isp1', False)
            self.assertFalse(targets['isp1']['state'])
            self.assertEqual(cmd_mock.call_count, 2)

            # Another False while already DOWN calls monitor_down_interval
            foomuuri.monitor_update_target(targets, {}, 'isp1', False)
            self.assertFalse(targets['isp1']['state'])
            int_mock.assert_called_once_with(
                targets, {}, targets['isp1'], 'target', 'isp1'
            )

            # Two Trues satisfy consecutive_up=2, but count_up=2 < history_up=3
            foomuuri.monitor_update_target(targets, {}, 'isp1', True)
            foomuuri.monitor_update_target(targets, {}, 'isp1', True)
            self.assertFalse(targets['isp1']['state'])
            self.assertEqual(cmd_mock.call_count, 2)

            # Third True satisfies both history_up=3 AND consecutive_up=2 -> UP
            foomuuri.monitor_update_target(targets, {}, 'isp1', True)
            self.assertTrue(targets['isp1']['state'])
            self.assertEqual(cmd_mock.call_count, 3)

    def test_update_groups_transitions_and_down_interval(self):
        """Verify group startup, UP->DOWN, down_interval, and DOWN->UP."""
        targets = {'t1': {'state': True}, 't2': {'state': False}}
        groups = {'g1': {'target': ['t1', 't2']}}
        with (
            unittest.mock.patch('foomuuri.monitor_state_command') as cmd_mock,
            unittest.mock.patch('foomuuri.monitor_down_interval') as int_mock,
        ):
            # Startup with one target up -> group becomes True and fires event
            foomuuri.monitor_update_groups(targets, groups)
            self.assertTrue(groups['g1']['state'])
            self.assertEqual(cmd_mock.call_count, 1)

            # All targets down -> group flips to False and fires event
            targets['t1']['state'] = False
            foomuuri.monitor_update_groups(targets, groups)
            self.assertFalse(groups['g1']['state'])
            self.assertEqual(cmd_mock.call_count, 2)

            # Still down -> calls monitor_down_interval
            foomuuri.monitor_update_groups(targets, groups)
            int_mock.assert_called_once_with(
                targets, groups, groups['g1'], 'group', 'g1'
            )

            # One target recovers -> group flips back to True
            targets['t2']['state'] = True
            foomuuri.monitor_update_groups(targets, groups)
            self.assertTrue(groups['g1']['state'])
            self.assertEqual(cmd_mock.call_count, 3)


class TestMonitorHelpersAndStatistics(unittest.TestCase):
    """Test env_cleanup, monitor_run_command, fping mangling, statistics."""

    def test_env_cleanup_and_monitor_run_command(self):
        """Sanitize env names and pass expected FOOMUURI_* environment."""
        self.assertEqual(foomuuri.env_cleanup('my-isp-äö1!'), 'my_isp_ao1_')

        targets = {
            'my-isp': {
                'state': True,
                'command_up': ['/usr/local/bin/event.sh'],
                'command_down': [],
            }
        }
        groups = {'main-grp': {'state': False}}

        # Empty command_down -> no-op
        with unittest.mock.patch('foomuuri.run_program_rc') as run_mock:
            foomuuri.monitor_run_command(
                targets,
                groups,
                targets['my-isp'],
                'target',
                'my-isp',
                'down',
                'info',
                None,
            )
        run_mock.assert_not_called()

        # Configured command_up -> receives sanitized env dict
        with unittest.mock.patch('foomuuri.run_program_rc') as run_mock:
            foomuuri.monitor_run_command(
                targets,
                groups,
                targets['my-isp'],
                'target',
                'my-isp',
                'up',
                'startup change',
                '...!',
            )
        run_mock.assert_called_once_with(
            ['/usr/local/bin/event.sh'],
            env={
                'FOOMUURI_CHANGE_TYPE': 'target',
                'FOOMUURI_CHANGE_NAME': 'my_isp',
                'FOOMUURI_CHANGE_STATE': 'up',
                'FOOMUURI_CHANGE_LOG': 'startup change',
                'FOOMUURI_CHANGE_HISTORY': '...!',
                'FOOMUURI_ALL_TARGET': 'my_isp',
                'FOOMUURI_ALL_GROUP': 'main_grp',
                'FOOMUURI_TARGET_my_isp': 'up',
                'FOOMUURI_GROUP_main_grp': 'down',
            },
        )

    def test_mangle_fping_command_variants_and_warning(self):
        """Mangle fping options and warn on squiet/interval mismatch."""
        cases = (
            (['curl', 'https://example.com'], ['curl', 'https://example.com']),
            (
                ['fping', '8.8.4.4'],
                [
                    'fping',
                    '--loop',
                    '--squiet=1',
                    '--interval=1000',
                    '8.8.4.4',
                ],
            ),
            (
                ['fping', '--squiet=2', '8.8.4.4'],
                [
                    'fping',
                    '--loop',
                    '--interval=2000',
                    '--squiet=2',
                    '8.8.4.4',
                ],
            ),
            (
                ['fping', '--interval=3000', '8.8.4.4'],
                [
                    'fping',
                    '--loop',
                    '--squiet=3',
                    '--interval=3000',
                    '8.8.4.4',
                ],
            ),
            (
                ['fping', '--interval=500', '--loop', '8.8.4.4'],
                ['fping', '--interval=500', '--loop', '8.8.4.4'],
            ),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(
                    foomuuri.mangle_fping_command('isp1', {'command': raw}),
                    expected,
                )

        with unittest.mock.patch('foomuuri.warning') as warn_mock:
            foomuuri.mangle_fping_command(
                'isp1',
                {
                    'command': [
                        'fping',
                        '--squiet=2',
                        '--interval=1000',
                        '1.1.1.1',
                    ]
                },
            )
        warn_mock.assert_called_once()
        self.assertIn(
            'Mismatching "--squiet" and "--interval"',
            warn_mock.call_args.args[0],
        )

    def test_monitor_write_statistics_saves_groups_and_targets(self):
        """Serialize both group and target statistics to monitor stats file."""
        targets = {
            'isp1': {
                'consecutive_up': 20,
                'consecutive_down': 10,
                'history_up': 80,
                'history_down': 30,
                'state': True,
                'history': [True, False],
                'time': [12.5, None],
            }
        }
        groups = {'grp1': {'target': ['isp1'], 'state': True}}
        with unittest.mock.patch('foomuuri.save_file') as save_mock:
            foomuuri.monitor_write_statistics(targets, groups)
        save_mock.assert_called_once()
        self.assertEqual(
            save_mock.call_args.args,
            (
                foomuuri.state_file('monitor_statistics_file'),
                {
                    'grp1': {
                        'type': 'group',
                        'target': ['isp1'],
                        'state': True,
                        'history': [],
                        'time': [],
                    },
                    'isp1': {
                        'type': 'target',
                        'consecutive_up': 20,
                        'consecutive_down': 10,
                        'history_up': 80,
                        'history_down': 30,
                        'state': True,
                        'history': [True, False],
                        'time': [12.5, None],
                    },
                },
            ),
        )

    def test_monitor_write_statistics_renames_colliding_group(self):
        """Rename group key when a target already uses the same name."""
        target_cfg = {
            'consecutive_up': 20,
            'consecutive_down': 10,
            'history_up': 80,
            'history_down': 30,
            'state': True,
            'history': [True],
            'time': [5.0],
        }
        targets = {'isp1': target_cfg}
        with unittest.mock.patch('foomuuri.save_file') as save_mock:
            foomuuri.monitor_write_statistics(
                targets, {'isp1': {'target': ['isp1'], 'state': False}}
            )
        saved = save_mock.call_args.args[1]
        self.assertEqual(saved['isp1']['type'], 'target')
        self.assertEqual(saved['isp1_1']['type'], 'group')
        self.assertFalse(saved['isp1_1']['state'])

        groups = {
            'isp1_1': {'target': ['isp1'], 'state': True},
            'isp1': {'target': ['isp1'], 'state': False},
        }
        with unittest.mock.patch('foomuuri.save_file') as save_mock:
            foomuuri.monitor_write_statistics(targets, groups)
        saved = save_mock.call_args.args[1]
        self.assertEqual(saved['isp1']['type'], 'target')
        self.assertEqual(saved['isp1_1']['type'], 'group')
        self.assertTrue(saved['isp1_1']['state'])
        self.assertEqual(saved['isp1_2']['type'], 'group')
        self.assertFalse(saved['isp1_2']['state'])

    def test_monitor_read_target_fd_multilines_partial_utf8_and_eof(self):
        """Drain multiple lines, buffer partial lines, tolerate bad UTF-8."""
        r_fd, w_fd = os.pipe()
        os.set_blocking(r_fd, False)
        reader = os.fdopen(r_fd, 'rb', closefd=True)
        parsed = []
        closed = []
        targets = {'isp1': {'proc': unittest.mock.MagicMock(), 'buf': b''}}
        try:
            with (
                unittest.mock.patch(
                    'foomuuri.monitor_parse_line',
                    side_effect=lambda _t, _g, tgt, line: parsed.append(
                        (tgt, line)
                    ),
                ),
                unittest.mock.patch(
                    'foomuuri.monitor_close_target',
                    side_effect=lambda _t, _g, tgt: closed.append(tgt),
                ),
            ):
                # Multiple lines + invalid UTF-8 + incomplete trailing line
                os.write(w_fd, b'OK\nERROR \xff\npart')
                foomuuri.monitor_read_target_fd(targets, {}, 'isp1', reader)
                self.assertEqual(
                    parsed, [('isp1', 'OK'), ('isp1', 'ERROR \ufffd')]
                )
                self.assertEqual(targets['isp1']['buf'], b'part')
                self.assertEqual(closed, [])

                # Complete partial line + trailing data without newline at EOF
                os.write(w_fd, b'ial\nfinal')
                os.close(w_fd)
                w_fd = -1
                foomuuri.monitor_read_target_fd(targets, {}, 'isp1', reader)
                self.assertEqual(
                    parsed,
                    [
                        ('isp1', 'OK'),
                        ('isp1', 'ERROR \ufffd'),
                        ('isp1', 'partial'),
                        ('isp1', 'final'),
                    ],
                )
                self.assertEqual(targets['isp1']['buf'], b'')
                self.assertEqual(closed, ['isp1'])
        finally:
            if w_fd >= 0:
                os.close(w_fd)
            reader.close()

    def test_monitor_terminate_targets_handles_missing_proc_key(self):
        """Missing 'proc' key in target cfg does not raise KeyError."""
        targets: dict = {'isp1': {}}
        foomuuri.monitor_terminate_targets(targets)
        self.assertEqual(targets, {'isp1': {}})
