"""Unit tests for CLI commands (stop, block, status, reload, set)."""
# pylint: disable=import-error

import copy
import io
import pathlib
import shutil
import signal
import tempfile
import unittest
from unittest import mock

import foomuuri


class _CliTestBase(unittest.TestCase):
    """Isolate global CONFIG, INTERNAL, and OUT for CLI command tests."""

    def setUp(self):
        """Prepare isolated temp directories and patched global state."""
        root = pathlib.Path(tempfile.mkdtemp(prefix='foomuuri-cli-'))
        self.addCleanup(shutil.rmtree, root)
        self.work_dir = root

        cfg = copy.deepcopy(foomuuri.CONFIG)
        cfg.state_dir = root
        cfg.run_dir = root
        cfg.share_dir = root
        self.cfg = cfg

        state = copy.deepcopy(foomuuri.INTERNAL)
        state.command = ''
        state.parameters = []
        state.catch_all_interface_zone = ''
        self.state = state

        self.out = []
        for attr, value in (
            ('CONFIG', cfg),
            ('INTERNAL', state),
            ('OUT', self.out),
        ):
            self.enterContext(mock.patch.object(foomuuri, attr, value))


class TestCommandStopAndBlock(_CliTestBase):
    """Test command_stop() and command_block()."""

    def test_command_stop_writes_delete_ruleset_and_applies(self):
        """Stop parses hooks, saves delete table ruleset, and calls apply."""
        config = {'hook': [('f:1: ', ['post_stop', '/bin/stopped'])]}
        with (
            mock.patch('foomuuri.minimal_config', return_value=config),
            mock.patch('foomuuri.apply_final', return_value=0) as apply_mock,
        ):
            ret = foomuuri.command_stop()

        self.assertEqual(ret, 0)
        apply_mock.assert_called_once_with()
        self.assertEqual(self.state.post_stop, ['/bin/stopped'])
        next_file = foomuuri.state_file('next_file')
        self.assertEqual(
            next_file.read_text(encoding='utf-8'),
            'table inet foomuuri\ndelete table inet foomuuri\n',
        )

    def test_command_block_loads_block_ruleset(self):
        """Block invokes nft with share_dir/block.fw and returns its code."""
        with (
            mock.patch('foomuuri.minimal_config') as min_mock,
            mock.patch('foomuuri.run_program_rc', return_value=5) as run_mock,
        ):
            ret = foomuuri.command_block()

        self.assertEqual(ret, 5)
        min_mock.assert_called_once_with()
        run_mock.assert_called_once_with(
            ['nft', '--file', self.work_dir / 'block.fw']
        )


class TestCommandStatus(_CliTestBase):
    """Test parse_active_interface_zone() and command_status()."""

    def test_parse_active_interface_zone_skips_lo_and_handles_empty(self):
        """Extract interface->zone mapping while skipping lo and empty json."""
        with mock.patch('foomuuri.nft_json', return_value=None):
            self.assertEqual(foomuuri.parse_active_interface_zone(), {})

        nft_data = {
            'nftables': [
                {'metainfo': {'version': '1.0'}},
                {
                    'map': {
                        'elem': [
                            [
                                'lo',
                                {'jump': {'target': 'localhost-localhost'}},
                            ],
                            ['eth0', {'jump': {'target': 'public-localhost'}}],
                            ['eth1', {'jump': {'target': 'lan-localhost'}}],
                        ]
                    }
                },
            ]
        }
        with mock.patch('foomuuri.nft_json', return_value=nft_data):
            self.assertEqual(
                foomuuri.parse_active_interface_zone(),
                {'eth0': 'public', 'eth1': 'lan'},
            )

    @mock.patch('foomuuri.fail')
    def test_status_when_not_running_fails(self, fail_mock):
        """Missing foomuuri table calls fail() and returns 1."""
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones', return_value={'localhost': []}
            ),
            mock.patch('foomuuri.nft_json', return_value={'nftables': []}),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 1)
        fail_mock.assert_called_once_with('Foomuuri is not running')

    def test_status_running_daemons_firewalld_and_zones(self):
        """Print running daemons, firewalld warning, and zone table."""
        (self.work_dir / 'foomuuri-dbus.pid').write_text(
            '4321\n', encoding='utf-8'
        )
        (self.work_dir / 'foomuuri-monitor.pid').write_text(
            '9999\n', encoding='utf-8'
        )
        self.state.catch_all_interface_zone = 'public'

        def fake_nft_json(cmd):
            if cmd == 'list tables':
                return {
                    'nftables': [
                        {'table': {'name': 'foomuuri'}},
                        {'table': {'name': 'firewalld'}},
                    ]
                }
            return {
                'nftables': [
                    {
                        'map': {
                            'elem': [
                                [
                                    'eth0',
                                    {'jump': {'target': 'public-localhost'}},
                                ]
                            ]
                        }
                    }
                ]
            }

        def fake_kill(pid, _sig):
            if pid == 9999:
                raise ProcessLookupError

        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones',
                return_value={'localhost': [], 'public': ['eth0']},
            ),
            mock.patch('foomuuri.nft_json', side_effect=fake_nft_json),
            mock.patch('os.kill', side_effect=fake_kill),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 0)
        warn_mock.assert_called_once_with('Firewalld is running')
        output = buf.getvalue()
        self.assertIn('Foomuuri is running', output)
        self.assertIn('Foomuuri-dbus is running, PID 4321', output)
        self.assertIn('Foomuuri-monitor is not running', output)
        self.assertIn('public', output)
        self.assertIn('eth0 *', output)

    def test_status_warns_when_no_interfaces_assigned(self):
        """Print warning line when no interfaces are assigned to any zone."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones', return_value={'localhost': []}
            ),
            mock.patch(
                'foomuuri.nft_json',
                side_effect=[
                    None,
                    {'nftables': [{'table': {'name': 'foomuuri'}}]},
                ],
            ),
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 0)
        self.assertIn(
            'Warning: There are no interfaces assigned to any zones',
            buf.getvalue(),
        )


class TestCommandReloadAndTryReload(_CliTestBase):
    """Test command_reload(), input_timeout(), and command_try_reload()."""

    def test_reload_forwards_flags_and_handles_subcommand_errors(self):
        """Reload forwards --flags with timeout=None; only start is fatal."""
        argv = ['foomuuri', '--verbose', '--set=etc_dir=/tmp', 'reload']
        with (
            mock.patch('sys.argv', argv),
            mock.patch('foomuuri.run_program_rc', side_effect=[0, 1]) as run,
        ):
            ret = foomuuri.command_reload()

        self.assertEqual(ret, 0)
        self.assertEqual(
            run.call_args_list,
            [
                mock.call(
                    ['foomuuri', '--verbose', '--set=etc_dir=/tmp', 'start'],
                    timeout=None,
                ),
                mock.call(
                    [
                        'foomuuri',
                        '--verbose',
                        '--set=etc_dir=/tmp',
                        'iplist',
                        'refresh',
                    ],
                    timeout=None,
                ),
            ],
        )

        with (
            mock.patch('sys.argv', argv),
            mock.patch('foomuuri.run_program_rc', return_value=2) as run,
        ):
            ret = foomuuri.command_reload()

        self.assertEqual(ret, 2)
        run.assert_called_once()

    def test_input_timeout_normal_and_interrupted(self):
        """input_timeout() returns answer or '' on KeyboardInterrupt/EOF."""
        with (
            mock.patch('signal.signal'),
            mock.patch('signal.alarm') as alarm_mock,
            mock.patch('builtins.input', return_value='yes'),
        ):
            self.assertEqual(foomuuri.input_timeout('Prompt? ', 15), 'yes')
        self.assertEqual(
            alarm_mock.call_args_list, [mock.call(15), mock.call(0)]
        )

        for exc in (KeyboardInterrupt, EOFError):
            with self.subTest(exc=exc):
                buf = io.StringIO()
                with (
                    mock.patch('signal.signal'),
                    mock.patch('signal.alarm') as alarm_mock,
                    mock.patch('builtins.input', side_effect=exc),
                    mock.patch('sys.stdout', buf),
                ):
                    self.assertEqual(foomuuri.input_timeout('Prompt? ', 5), '')
                self.assertIn('Timeout', buf.getvalue())
                self.assertEqual(
                    alarm_mock.call_args_list, [mock.call(5), mock.call(0)]
                )

    def test_try_reload_fails_if_old_ruleset_unreadable(self):
        """Abort try-reload when nft fails to read current ruleset."""
        for old_rules in (None, 'netlink: Error: Operation not permitted\n'):
            with self.subTest(old_rules=old_rules):
                buf = io.StringIO()
                with (
                    mock.patch('foomuuri.minimal_config'),
                    mock.patch(
                        'foomuuri.run_program_pipe', return_value=old_rules
                    ),
                    mock.patch('foomuuri.command_reload') as reload_mock,
                    mock.patch('foomuuri.fail') as fail_mock,
                    mock.patch('sys.stdout', buf),
                ):
                    ret = foomuuri.command_try_reload()
                self.assertEqual(ret, 1)
                fail_mock.assert_called_once_with('Failed to read old ruleset')
                reload_mock.assert_not_called()

    def test_try_reload_returns_reload_error(self):
        """Return command_reload() error without prompting or reverting."""
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='table inet foomuuri {\n}\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=4),
            mock.patch('foomuuri.input_timeout') as prompt_mock,
            mock.patch('foomuuri.apply_final') as apply_mock,
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 4)
        prompt_mock.assert_not_called()
        apply_mock.assert_not_called()

    def test_try_reload_accepted_returns_zero(self):
        """Answering 'yes' keeps new ruleset and returns 0 without revert."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='table inet foomuuri {\n}\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=0),
            mock.patch('foomuuri.input_timeout', return_value='Yes'),
            mock.patch('foomuuri.apply_final') as apply_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 0)
        apply_mock.assert_not_called()

    def test_try_reload_reverts_to_old_config_on_no_or_timeout(self):
        """Declining or timing out restores old ruleset and returns >= 2."""
        old = 'table inet foomuuri {\n\tchain input {}\n}\n'
        for answer, apply_rc, expected_rc in (('no', 0, 2), ('', 1, 3)):
            with self.subTest(answer=answer, apply_rc=apply_rc):
                buf = io.StringIO()
                with (
                    mock.patch('foomuuri.minimal_config'),
                    mock.patch('foomuuri.run_program_pipe', return_value=old),
                    mock.patch('foomuuri.command_reload', return_value=0),
                    mock.patch('foomuuri.input_timeout', return_value=answer),
                    mock.patch('foomuuri.warning') as warn_mock,
                    mock.patch(
                        'foomuuri.apply_final', return_value=apply_rc
                    ) as apply_mock,
                    mock.patch('sys.stdout', buf),
                ):
                    ret = foomuuri.command_try_reload()

                self.assertEqual(ret, expected_rc)
                self.assertEqual(self.state.command, 'start')
                warn_mock.assert_called_once_with('Revert to old config')
                apply_mock.assert_called_once_with()
                saved = foomuuri.state_file('next_file').read_text(
                    encoding='utf-8'
                )
                self.assertIn('delete table inet foomuuri', saved)
                self.assertIn(old, saved)

    def test_try_reload_reverts_to_empty_if_not_previously_running(self):
        """Revert to empty ruleset when Foomuuri was not running before."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='Error: No such file or directory\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=0),
            mock.patch('foomuuri.input_timeout', return_value=''),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.apply_final', return_value=0) as apply_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 2)
        warn_mock.assert_called_once_with(
            'Revert to empty ruleset. Foomuuri was not running.'
        )
        apply_mock.assert_called_once_with()
        saved = foomuuri.state_file('next_file').read_text(encoding='utf-8')
        self.assertEqual(
            saved, 'table inet foomuuri\ndelete table inet foomuuri\n\n\n'
        )


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestCommandSetWithDbus(_CliTestBase):
    """Test command_set() when python-dbus is installed."""

    def test_invalid_parameters_calls_help(self):
        """Malformed parameters fall back to command_help()."""
        for params in ([], ['interface', 'eth0'], ['zone', 'public']):
            with self.subTest(params=params):
                self.state.parameters = params
                with mock.patch(
                    'foomuuri.command_help', return_value=1
                ) as help_mock:
                    ret = foomuuri.command_set()
                self.assertEqual(ret, 1)
                help_mock.assert_called_once_with()

    def test_change_zone_and_remove_interface(self):
        """Change zone or remove interface via D-Bus object methods."""
        obj = mock.MagicMock()
        bus = mock.MagicMock()
        bus.get_object.return_value = obj

        self.state.parameters = ['interface', 'eth0', 'zone', 'public']
        with mock.patch('dbus.SystemBus', return_value=bus):
            self.assertEqual(foomuuri.command_set(), 0)
        bus.get_object.assert_called_once_with(
            'fi.foobar.Foomuuri1', '/fi/foobar/Foomuuri1'
        )
        obj.changeZoneOfInterface.assert_called_once_with('public', 'eth0')

        for empty_zone in ('-', ''):
            with self.subTest(zone=empty_zone):
                obj.reset_mock()
                self.state.parameters = [
                    'interface',
                    'eth0',
                    'zone',
                    empty_zone,
                ]
                with mock.patch('dbus.SystemBus', return_value=bus):
                    self.assertEqual(foomuuri.command_set(), 0)
                obj.removeInterface.assert_called_once_with('', 'eth0')

    def test_dbus_connect_and_modify_errors_fail(self):
        """DBusException on connect or method call triggers fail()."""
        self.state.parameters = ['interface', 'eth0', 'zone', 'public']
        exc = foomuuri.dbus.exceptions.DBusException('bus down')
        with (
            mock.patch('dbus.SystemBus', side_effect=exc),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_set()
        fail_mock.assert_called_once_with(
            "Can't connect to Foomuuri D-Bus: bus down"
        )

        obj = mock.MagicMock()
        obj.changeZoneOfInterface.side_effect = (
            foomuuri.dbus.exceptions.DBusException('denied')
        )
        bus = mock.MagicMock()
        bus.get_object.return_value = obj
        with (
            mock.patch('dbus.SystemBus', return_value=bus),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_set()
        fail_mock.assert_called_once_with("Can't modify interface: denied")


@unittest.skipIf(foomuuri.HAVE_DBUS, 'python-dbus is installed')
class TestCommandSetWithoutDbus(_CliTestBase):
    """Test command_set() when python-dbus is not installed."""

    @mock.patch('foomuuri.fail')
    def test_command_set_fails_without_dbus(self, fail_mock):
        """Report missing python-dbus when HAVE_DBUS is False."""
        self.assertEqual(foomuuri.command_set(), 0)
        fail_mock.assert_called_once_with('No python-dbus installed')


class TestAlarmHandler(unittest.TestCase):
    """Test alarm_handler() signal callback."""

    def test_alarm_handler_raises_keyboard_interrupt(self):
        """alarm_handler() raises KeyboardInterrupt to abort input()."""
        with self.assertRaises(KeyboardInterrupt):
            foomuuri.alarm_handler(signal.SIGALRM, None)
